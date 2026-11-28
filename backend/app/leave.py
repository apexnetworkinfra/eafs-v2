"""Step 6: leave requests, balances and approvals.

Balances are computed when read: entitlement + Manager adjustments - approved working days in
that calendar year. Days are recounted from the holiday calendar every time, so a holiday added
after approval refunds the day automatically. Pending days are held back when a new request is
checked (available = balance - pending). Attendance tables are never written: approved leave is
overlaid at read time by attendance_management.daily_data and counted by payroll_source.
"""
import hashlib,json
from datetime import date,timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,Header,Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field,field_validator
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin
from .attendance import live
from .correction_policy import organization_today,unpaid_period

router=APIRouter(prefix='/api/v1/leave',tags=['leave'])
KINDS=('CL','SL','EL')
ENTITLEMENT={'CL':Decimal(12),'SL':Decimal(6),'EL':Decimal(12)}
NAMES={'CL':'Casual leave','SL':'Sick leave','EL':'Earned leave'}
SL_BACKDATE_DAYS=7
MAX_SPAN_DAYS=62
Kind=Literal['CL','SL','EL']

class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Apply(Model):
    kind:Kind
    start_date:date
    end_date:date
    half:Literal['NONE','FIRST','SECOND']='NONE'
    reason:str=Field(default='',max_length=1000)
class Note(Model):
    note:str=Field(default='',max_length=1000)
class Adjust(Model):
    employee_id:UUID
    year:int=Field(ge=2000,le=2100)
    kind:Kind
    days:Decimal=Field(ge=-366,le=366)
    reason:str=Field(min_length=1,max_length=1000)
    @field_validator('days')
    @classmethod
    def halves(cls,v):
        if v==0 or (v*2)%1!=0:raise ValueError('Use a non-zero number of days in steps of 0.5')
        return v

# ---------- day counting ----------
def holidays(conn,branch,start,end):
    return {r['holiday_date'] for r in conn.execute('SELECT holiday_date FROM scheduled_holidays WHERE active AND holiday_date BETWEEN %s AND %s AND (branch_id IS NULL OR branch_id=%s)',(start,end,branch))}

def working_days(conn,branch,start,end,half='NONE',off=None):
    """Mon-Sat working days in [start,end], skipping Sundays and the branch's holidays (no sandwich rule)."""
    off=holidays(conn,branch,start,end) if off is None else off
    days=[];day=start
    while day<=end:
        if day.weekday()!=6 and day not in off:days.append(day)
        day+=timedelta(days=1)
    return days

def count(days,half):
    return Decimal('0.5') if half!='NONE' and days else Decimal(len(days))

def days_in_year(conn,row,year,cache=None):
    start=max(row['start_date'],date(year,1,1));end=min(row['end_date'],date(year,12,31))
    if start>end:return Decimal(0)
    key=(row['branch_id'],start,end)
    if cache is not None and key in cache:days=cache[key]
    else:
        days=working_days(conn,row['branch_id'],start,end)
        if cache is not None:cache[key]=days
    return count(days,row['half'])

def balances(conn,employee,year,exclude=None):
    """Per kind: entitlement, adjustments, used (approved), pending, balance, available."""
    rows=conn.execute("SELECT * FROM leave_requests WHERE employee_id=%s AND status IN ('PENDING','APPROVED') AND start_date<=%s AND end_date>=%s",(employee,date(year,12,31),date(year,1,1))).fetchall()
    adjusted={r['kind']:r['days'] for r in conn.execute('SELECT kind,sum(days) AS days FROM leave_adjustments WHERE employee_id=%s AND year=%s GROUP BY kind',(employee,year))}
    out={};cache={}
    for kind in KINDS:
        used=sum((days_in_year(conn,r,year,cache) for r in rows if r['kind']==kind and r['status']=='APPROVED' and r['id']!=exclude),Decimal(0))
        pending=sum((days_in_year(conn,r,year,cache) for r in rows if r['kind']==kind and r['status']=='PENDING' and r['id']!=exclude),Decimal(0))
        total=ENTITLEMENT[kind]+Decimal(adjusted.get(kind) or 0);balance=total-used
        out[kind]={'kind':kind,'name':NAMES[kind],'entitlement':ENTITLEMENT[kind],'adjustments':Decimal(adjusted.get(kind) or 0),'total':total,'used':used,'pending':pending,'balance':balance,'available':balance-pending}
    return out

def fmt(d):return f"{d.day} {d.strftime('%b')}"
def span(row):return fmt(row['start_date']) if row['start_date']==row['end_date'] else f"{fmt(row['start_date'])}–{fmt(row['end_date'])}"
def days_text(value):
    value=Decimal(value);n=int(value) if value==value.to_integral() else float(value)
    return f"{n} day" if value==1 else f"{n} days"

def describe(row,name=None):
    """'Priya applied for 2 days CL, 30 Nov–1 Dec' for management, '2 days CL (30 Nov–1 Dec)' otherwise."""
    text=f"{days_text(row['days'])} {row['kind']}"+(' (half day)' if row['half']!='NONE' else '')
    return f"{name} applied for {text}, {span(row)}" if name else f"{text} ({span(row)})"

# ---------- helpers ----------
def body_hash(body):return hashlib.sha256(json.dumps(jsonable_encoder(body),sort_keys=True).encode()).hexdigest()

def notify(conn,row,kind,stamp=None):
    stamp=stamp or conn.execute('SELECT clock_timestamp() AS t').fetchone()['t']
    if kind=='SUBMITTED':
        people=[r['id'] for r in conn.execute("SELECT id FROM employees WHERE active AND id<>%s AND (role='MANAGER' OR role='LOCATION_ADMIN' AND branch_id=%s)",(row['employee_id'],row['branch_id']))]
        for person in people:conn.execute("SELECT notify_user(%s,'LEAVE_SUBMITTED',%s,'Leave',%s,'MANAGEMENT',%s,%s)",(person,row['id'],f"leave:{row['id']}:SUBMITTED",row['branch_id'],stamp))
    else:
        conn.execute("SELECT notify_user(%s,%s,%s,'Leave',%s,'EMPLOYEE',%s,%s)",(row['employee_id'],'LEAVE_'+kind,row['id'],f"leave:{row['id']}:{kind}",row['branch_id'],stamp))

def event(conn,row,kind,actor,note=''):
    conn.execute('INSERT INTO leave_request_events(request_id,kind,actor_id,actor_role,note) VALUES(%s,%s,%s,%s,%s)',(row['id'],kind,actor['id'],actor['role'],note))

SELECT="""SELECT r.*,e.name AS employee_name,e.employee_code,b.name AS branch_name,
 d.kind AS decision,d.note AS decision_note,d.actor_id AS decided_by,d.created_at AS decided_at,p.name AS decided_by_name
 FROM leave_requests r JOIN employees e ON e.id=r.employee_id JOIN branches b ON b.id=r.branch_id
 LEFT JOIN LATERAL(SELECT * FROM leave_request_events x WHERE x.request_id=r.id AND x.kind<>'SUBMITTED' ORDER BY x.seq DESC LIMIT 1) d ON true
 LEFT JOIN employees p ON p.id=d.actor_id"""

def load(conn,id,actor,lock=False):
    if lock:conn.execute('SELECT id FROM leave_requests WHERE id=%s FOR UPDATE',(id,))
    row=conn.execute(SELECT+' WHERE r.id=%s',(id,)).fetchone()
    if not row or actor['role']=='EMPLOYEE' and row['employee_id']!=actor['id'] or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Leave request unavailable')
    return row

def view(conn,row):
    out=dict(row)
    if row['status']=='PENDING':
        b=balances(conn,row['employee_id'],row['start_date'].year,exclude=row['id'])[row['kind']]
        out['balance_after']=b['balance']-days_in_year(conn,row,row['start_date'].year)
    return out

def years(row):return range(row['start_date'].year,row['end_date'].year+1)

def check_balance(conn,row,exclude=None,pending=True):
    for year in years(row):
        need=days_in_year(conn,row,year)
        if not need:continue
        b=balances(conn,row['employee_id'],year,exclude)[row['kind']];left=b['available'] if pending else b['balance']
        if need>left:
            raise HTTPException(422,f"Not enough {NAMES[row['kind']]} for {year}: {days_text(need)} requested, {days_text(max(left,Decimal(0)))} available"+(' after pending requests' if pending and b['pending'] else '')+'.')

def paid_months(conn,row):
    """Leave changes payroll, so a Paid salary month locks it, as with attendance corrections."""
    month=row['start_date'].replace(day=1)
    while month<=row['end_date']:
        unpaid_period(conn,row['employee_id'],month)
        month=(month+timedelta(days=32)).replace(day=1)

def approver(conn,actor,row):
    lock_identity(conn);require_live_admin(conn,actor)
    if row['employee_id']==actor['id']:raise HTTPException(403,'You cannot decide your own leave request')
    if actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Leave request unavailable')

def approved_on(conn,day,employees=None):
    """Approved leave covering one day, keyed by employee (used by attendance and dashboard)."""
    rows=conn.execute("SELECT id,employee_id,branch_id,kind,half FROM leave_requests WHERE status='APPROVED' AND %s BETWEEN start_date AND end_date AND (%s::uuid[] IS NULL OR employee_id=ANY(%s))",(day,employees,employees)).fetchall()
    return {r['employee_id']:r for r in rows}

def approved_between(conn,employee,start,end):
    return conn.execute("SELECT id,employee_id,branch_id,kind,half,start_date,end_date FROM leave_requests WHERE status='APPROVED' AND employee_id=%s AND start_date<=%s AND end_date>=%s",(employee,end,start)).fetchall()

# ---------- endpoints ----------
@router.get('/me/balance')
def my_balance(year:int|None=Query(None,ge=2000,le=2100),actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor);today=organization_today(conn);year=year or today.year
        upcoming=conn.execute('SELECT id,name,holiday_date FROM scheduled_holidays WHERE active AND holiday_date>=%s AND (branch_id IS NULL OR branch_id=%s) ORDER BY holiday_date LIMIT 5',(today,person['branch_id'])).fetchall()
        return {'year':year,'server_date':today,'balances':list(balances(conn,person['id'],year).values()),'upcoming_holidays':upcoming,'rules':{'sl_backdate_days':SL_BACKDATE_DAYS,'max_span_days':MAX_SPAN_DAYS}}

@router.get('/employees/{employee_id}/balance')
def employee_balance(employee_id:UUID,year:int|None=Query(None,ge=2000,le=2100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE' and employee_id!=actor['id']:raise HTTPException(404,'Employee unavailable')
    with database() as conn:
        if actor['role']!='EMPLOYEE':require_live_admin(conn,actor)
        person=conn.execute('SELECT id,branch_id FROM employees WHERE id=%s',(employee_id,)).fetchone()
        if not person or actor['role']=='LOCATION_ADMIN' and person['branch_id']!=actor['branch_id']:raise HTTPException(404,'Employee unavailable')
        year=year or organization_today(conn).year
        adjustments=conn.execute('SELECT a.*,e.name AS created_by_name FROM leave_adjustments a JOIN employees e ON e.id=a.created_by WHERE a.employee_id=%s AND a.year=%s ORDER BY a.seq DESC',(employee_id,year)).fetchall()
        return {'year':year,'employee_id':employee_id,'balances':list(balances(conn,employee_id,year).values()),'adjustments':adjustments}

@router.get('/preview')
def preview(kind:Kind,start_date:date,end_date:date,half:Literal['NONE','FIRST','SECOND']='NONE',actor=Depends(current_employee)):
    """Live line for the Apply sheet: working days and what is left after this request."""
    with database() as conn:
        person=live(conn,actor)
        if end_date<start_date or (end_date-start_date).days>MAX_SPAN_DAYS:raise HTTPException(422,'Choose a valid date range')
        days=count(working_days(conn,person['branch_id'],start_date,end_date),half if start_date==end_date else 'NONE')
        b=balances(conn,person['id'],start_date.year)[kind]
        return {'days':days,'available':b['available'],'left_after':b['available']-days}

@router.post('/requests',status_code=201)
def submit(body:Apply,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Only employees can apply for leave here')
    digest=body_hash(body.model_dump(mode='json'))
    with database() as conn:
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));person=live(conn,actor)
        old=conn.execute('SELECT id,fingerprint FROM leave_requests WHERE employee_id=%s AND request_key=%s',(person['id'],key)).fetchone()
        if old:
            if old['fingerprint']!=digest:raise HTTPException(409,'This request key was already used for a different leave request')
            return jsonable_encoder(view(conn,load(conn,old['id'],actor)))
        if not person['branch_id']:raise HTTPException(422,'Your branch is not set. Ask HR to assign your branch first.')
        if body.end_date<body.start_date:raise HTTPException(422,'The end date is before the start date.')
        if body.half!='NONE' and body.start_date!=body.end_date:raise HTTPException(422,'Half day is only for a single-day leave.')
        if (body.end_date-body.start_date).days>MAX_SPAN_DAYS:raise HTTPException(422,f'A single request can cover at most {MAX_SPAN_DAYS+1} calendar days. Split it into smaller requests.')
        today=organization_today(conn)
        if body.kind=='SL':
            if body.start_date<today-timedelta(days=SL_BACKDATE_DAYS):raise HTTPException(422,f'Sick leave can start at most {SL_BACKDATE_DAYS} days in the past.')
        elif body.start_date<today:raise HTTPException(422,f"{NAMES[body.kind]} must start today or later.")
        if body.end_date>date(today.year+1,12,31):raise HTTPException(422,'Leave can be requested for this year and next year only.')
        days=count(working_days(conn,person['branch_id'],body.start_date,body.end_date),body.half)
        if not days:raise HTTPException(422,'These dates are Sundays or holidays. There are no working days to take as leave.')
        clash=conn.execute("SELECT kind,start_date,end_date,status FROM leave_requests WHERE employee_id=%s AND status IN ('PENDING','APPROVED') AND start_date<=%s AND end_date>=%s ORDER BY start_date LIMIT 1",(person['id'],body.end_date,body.start_date)).fetchone()
        if clash:raise HTTPException(422,f"These dates overlap your {clash['status'].lower()} {clash['kind']} request ({span(clash)}).")
        draft={'id':None,'employee_id':person['id'],'branch_id':person['branch_id'],'kind':body.kind,'start_date':body.start_date,'end_date':body.end_date,'half':body.half}
        check_balance(conn,draft)
        row=conn.execute('INSERT INTO leave_requests(employee_id,branch_id,kind,start_date,end_date,half,days,reason,request_key,fingerprint) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
            (person['id'],person['branch_id'],body.kind,body.start_date,body.end_date,body.half,days,body.reason,key,digest)).fetchone()
        event(conn,row,'SUBMITTED',person);notify(conn,row,'SUBMITTED')
        return jsonable_encoder(view(conn,load(conn,row['id'],actor)))

@router.get('/requests')
def listing(status:Literal['PENDING','APPROVED','REJECTED','CANCELLED']|None=None,kind:Kind|None=None,branch_id:UUID|None=None,employee_id:UUID|None=None,start:date|None=None,end:date|None=None,
    q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id'] or branch_id:raise HTTPException(403,'Own requests only')
        employee_id=actor['id']
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    if start and end and start>end:raise HTTPException(422,'Invalid date range')
    with database() as conn:
        if actor['role']=='EMPLOYEE':live(conn,actor)
        else:require_live_admin(conn,actor)
        rows=conn.execute(SELECT+""" WHERE (%(status)s::text IS NULL OR r.status=%(status)s) AND (%(kind)s::text IS NULL OR r.kind=%(kind)s)
          AND (%(branch)s::uuid IS NULL OR r.branch_id=%(branch)s) AND (%(employee)s::uuid IS NULL OR r.employee_id=%(employee)s)
          AND (%(start)s::date IS NULL OR r.end_date>=%(start)s) AND (%(end)s::date IS NULL OR r.start_date<=%(end)s)
          AND (strpos(lower(e.name),lower(%(q)s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%(q)s))>0)
          ORDER BY CASE WHEN r.status='PENDING' THEN 0 ELSE 1 END,r.created_at DESC,r.id LIMIT %(limit)s OFFSET %(offset)s""",
          {'status':status,'kind':kind,'branch':branch_id,'employee':employee_id,'start':start,'end':end,'q':q.strip(),'limit':limit+1,'offset':offset}).fetchall()
        pending=conn.execute("SELECT count(*) AS n FROM leave_requests WHERE status='PENDING' AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR employee_id=%s)",(branch_id,branch_id,employee_id,employee_id)).fetchone()['n']
        return {'records':[view(conn,r) for r in rows[:limit]],'has_more':len(rows)>limit,'pending_count':pending,'server_date':organization_today(conn)}

@router.get('/requests/{id}')
def detail(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        row=load(conn,id,actor)
        history=conn.execute('SELECT x.*,e.name AS actor_name FROM leave_request_events x JOIN employees e ON e.id=x.actor_id WHERE x.request_id=%s ORDER BY x.seq',(id,)).fetchall()
        return {**view(conn,row),'events':history}

def decide(id,actor,status,kind,note,check=None):
    with database() as conn:
        row=load(conn,id,actor,lock=True)
        if actor['role']=='EMPLOYEE':
            conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
        else:approver(conn,actor,row)
        if check:check(conn,row)
        conn.execute('UPDATE leave_requests SET status=%s WHERE id=%s',(status,id))
        event(conn,row,kind,actor,note);notify(conn,row,kind)
        if actor['role']!='EMPLOYEE':audit(conn,actor['id'],'LEAVE_'+kind,id)
        return jsonable_encoder(view(conn,load(conn,id,actor)))

@router.post('/requests/{id}/approve')
def approve(id:UUID,body:Note|None=None,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Only HR/Admin or the Manager can approve leave')
    def check(conn,row):
        if row['status']!='PENDING':raise HTTPException(409,f"This request is already {row['status'].lower()}.")
        paid_months(conn,row);check_balance(conn,row,exclude=row['id'],pending=False)
    return decide(id,actor,'APPROVED','APPROVED',(body or Note()).note,check)

@router.post('/requests/{id}/reject')
def reject(id:UUID,body:Note,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Only HR/Admin or the Manager can reject leave')
    if not body.note:raise HTTPException(422,'Add a note telling the employee why the leave is rejected.')
    def check(conn,row):
        if row['status']!='PENDING':raise HTTPException(409,f"This request is already {row['status'].lower()}.")
    return decide(id,actor,'REJECTED','REJECTED',body.note,check)

@router.post('/requests/{id}/cancel')
def cancel(id:UUID,body:Note|None=None,actor=Depends(current_employee)):
    def check(conn,row):
        if actor['role']=='EMPLOYEE':
            if row['status']!='PENDING':raise HTTPException(409,'Only a pending request can be cancelled. Ask HR to cancel approved leave.')
        elif row['status'] not in ('PENDING','APPROVED'):raise HTTPException(409,f"This request is already {row['status'].lower()}.")
        if row['status']=='APPROVED':paid_months(conn,row)
    return decide(id,actor,'CANCELLED','CANCELLED',(body or Note()).note,check)

@router.get('/calendar')
def month_calendar(month:str=Query(pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),branch_id:UUID|None=None,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'HR/Admin or Manager access required')
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    first=date(int(month[:4]),int(month[5:]),1);last=(first+timedelta(days=32)).replace(day=1)-timedelta(days=1)
    with database() as conn:
        require_live_admin(conn,actor)
        rows=conn.execute(SELECT+" WHERE r.status IN ('PENDING','APPROVED') AND r.start_date<=%s AND r.end_date>=%s AND (%s::uuid IS NULL OR r.branch_id=%s) ORDER BY r.start_date,e.name",(last,first,branch_id,branch_id)).fetchall()
        return {'month':month,'start':first,'end':last,'records':rows}

@router.post('/adjustments',status_code=201)
def adjust(body:Adjust,actor=Depends(current_employee)):
    if actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager can adjust leave balances')
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor)
        person=conn.execute("SELECT id FROM employees WHERE id=%s AND role='EMPLOYEE' FOR UPDATE",(body.employee_id,)).fetchone()
        if not person:raise HTTPException(404,'Employee unavailable')
        b=balances(conn,body.employee_id,body.year)[body.kind]
        if b['available']+body.days<0:raise HTTPException(422,f"This would make the {NAMES[body.kind]} balance negative ({b['available']} available).")
        row=conn.execute('INSERT INTO leave_adjustments(employee_id,year,kind,days,reason,created_by) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(body.employee_id,body.year,body.kind,body.days,body.reason,actor['id'])).fetchone()
        audit(conn,actor['id'],'LEAVE_BALANCE_ADJUSTED',row['id'])
        return jsonable_encoder({**row,'balance':balances(conn,body.employee_id,body.year)[body.kind]})
