"""Audited authoritative overlays; captured punches and GPS are never rewritten."""
import hashlib,json
from datetime import date,datetime,timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Header,Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field,field_validator
from psycopg.types.json import Jsonb
from .db import database
from .security import current_employee
from .identity import lock_identity,require_live_admin
from .attendance import live
from .attendance_policy import server_clock,micros
from .correction_policy import organization_today,unpaid_period,branch_on,latest
router=APIRouter(prefix='/api/v1/corrections',tags=['attendance corrections'])
Issue=Literal['MISSING_IN','MISSING_OUT','INCORRECT_STATUS','MISSING_ATTENDANCE','OTHER']
class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Submit(Model):
    attendance_date:date
    issue_type:Issue
    explanation:str=Field(min_length=1,max_length=4000)
class Adjustment(Model):
    outcome:Literal['TIMES','FULL_DAY','HALF_DAY','LEAVE']
    punch_in:datetime|None=None
    punch_out:datetime|None=None
    reason:str=Field(min_length=1,max_length=4000)
    expected_fingerprint:str=Field(min_length=64,max_length=64)
    confirm:bool=False
    @field_validator('punch_in','punch_out')
    @classmethod
    def offset(cls,v):
        if v and v.tzinfo is None:raise ValueError('Administrative times require an explicit timezone offset')
        return v
class Decision(Adjustment):expected_revision:int=Field(ge=1)
class Reject(Model):
    expected_revision:int=Field(ge=1)
    reason:str=Field(default='',max_length=4000)
    confirm:bool=False
class ExceptionAdjustment(Adjustment):
    employee_id:UUID
    attendance_date:date

def scope(actor,branch,employee):
    if actor['role']=='EMPLOYEE' and actor['id']!=employee or actor['role']=='LOCATION_ADMIN' and actor['branch_id']!=branch:raise HTTPException(404,'Correction unavailable')

def write(conn,actor):
    lock_identity(conn)
    if actor['role']=='EMPLOYEE':
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
    else:require_live_admin(conn,actor)

def employee(conn,id):
    row=conn.execute("SELECT id,name,employee_code,branch_id,active FROM employees WHERE id=%s AND role='EMPLOYEE' FOR UPDATE",(id,)).fetchone()
    if not row:raise HTTPException(404,'Employee unavailable')
    return row

def eligible(conn,day):
    today=organization_today(conn)
    if day>today or day.replace(day=1)!=today.replace(day=1):raise HTTPException(422,'Employees may request only current-calendar-month dates up to today')

def receipt(conn,actor,key,body,operation):
    digest=hashlib.sha256(json.dumps(jsonable_encoder({'operation':operation,'body':body}),sort_keys=True).encode()).hexdigest()
    old=conn.execute('SELECT request_hash,response FROM correction_commands WHERE actor_id=%s AND operation_key=%s',(actor['id'],key)).fetchone()
    if old and old['request_hash']!=digest:raise HTTPException(409,'Idempotency key belongs to another operation')
    return digest,old['response'] if old else None

def recorded(conn,actor,key,digest,response):
    response=jsonable_encoder(response);conn.execute('INSERT INTO correction_commands(actor_id,operation_key,request_hash,response) VALUES(%s,%s,%s,%s)',(actor['id'],key,digest,Jsonb(response)));return response

def audit(conn,actor,person,branch,day,event,detail,request=None):
    conn.execute('INSERT INTO correction_audit(request_id,employee_id,branch_id,attendance_date,actor_id,actor_role,event,detail) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(request,person,branch,day,actor['id'],actor['role'],event,Jsonb(jsonable_encoder(detail))))

def notify(conn,row,kind):
    ids=[row['employee_id']] if kind!='SUBMITTED' else [r['id'] for r in conn.execute("SELECT id FROM employees WHERE active AND (role='MANAGER' OR role='LOCATION_ADMIN' AND branch_id=%s)",(row['branch_id'],))]
    for id in ids:conn.execute('INSERT INTO correction_events(event_key,recipient_id,branch_id,request_id,kind) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(event_key) DO NOTHING',(f"{row['id']}:{kind}:{id}",id,row['branch_id'],row['id'],kind))

def load(conn,id,actor,locked=False):
    row=conn.execute('SELECT r.*,e.name AS employee_name,e.employee_code,b.name AS branch_name FROM attendance_correction_requests r JOIN employees e ON e.id=r.employee_id JOIN branches b ON b.id=r.branch_id WHERE r.id=%s'+(' FOR UPDATE OF r' if locked else ''),(id,)).fetchone()
    if not row:raise HTTPException(404,'Correction unavailable')
    scope(actor,row['branch_id'],row['employee_id']);return row

def snapshot(conn,person,day):
    from .attendance_management import daily_data
    rows=daily_data(conn,{'role':'MANAGER','id':person,'branch_id':None},day,employee_id=person,include_inactive=True)
    if not rows:raise HTTPException(409,'Attendance state unavailable')
    state=jsonable_encoder(rows[0]);digest=hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()
    return state,digest

def info(conn,row,actor):
    state,digest=snapshot(conn,row['employee_id'],row['attendance_date'])
    raw=conn.execute("""SELECT id,punched_in_at,punched_out_at,in_location,out_location,shift_start_at,shift_end_at,shift_label FROM attendance
     WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%s ORDER BY punched_in_at""",(row['employee_id'],row['attendance_date'])).fetchall()
    history=conn.execute('SELECT * FROM correction_audit WHERE employee_id=%s AND attendance_date=%s AND (%s::uuid IS NULL OR branch_id=%s) ORDER BY seq',(row['employee_id'],row['attendance_date'],actor['branch_id'] if actor['role']=='LOCATION_ADMIN' else None,actor['branch_id'] if actor['role']=='LOCATION_ADMIN' else None)).fetchall()
    related=conn.execute('SELECT id,status,explanation,created_at,reviewed_at,rejection_reason,previous_request_id FROM attendance_correction_requests WHERE employee_id=%s AND attendance_date=%s AND branch_id=%s ORDER BY created_at',(row['employee_id'],row['attendance_date'],row['branch_id'])).fetchall()
    return {'request':row,'attendance':state,'fingerprint':digest,'original_evidence':raw,'history':history,'requests':related,'adjustment':latest(conn,row['employee_id'],row['attendance_date'])}

@router.post('',status_code=201)
def submit(body:Submit,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        write(conn,actor);digest,old=receipt(conn,actor,key,body.model_dump(mode='json'),'submit')
        if old:return old
        return create_request(conn,actor,body,key,digest)

def create_request(conn,actor,body,key,digest,previous=None):
    eligible(conn,body.attendance_date);unpaid_period(conn,actor['id'],body.attendance_date);branch=branch_on(conn,actor['id'],body.attendance_date)
    if conn.execute("SELECT 1 FROM attendance_correction_requests WHERE employee_id=%s AND attendance_date=%s AND issue_type=%s AND status='PENDING'",(actor['id'],body.attendance_date,body.issue_type)).fetchone():raise HTTPException(409,'A pending request already exists for this date and issue')
    row=conn.execute('INSERT INTO attendance_correction_requests(employee_id,branch_id,attendance_date,issue_type,explanation,previous_request_id) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(actor['id'],branch,body.attendance_date,body.issue_type,body.explanation,previous)).fetchone()
    state,_=snapshot(conn,actor['id'],body.attendance_date);audit(conn,actor,actor['id'],branch,body.attendance_date,'RESUBMITTED' if previous else 'SUBMITTED',{'explanation':body.explanation,'original_state':state,'previous_request_id':previous},row['id']);notify(conn,row,'SUBMITTED');return recorded(conn,actor,key,digest,row)

@router.post('/{id}/resubmit',status_code=201)
def resubmit(id:UUID,body:Submit,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        write(conn,actor);digest,old=receipt(conn,actor,key,body.model_dump(mode='json'),'resubmit:'+str(id))
        if old:return old
        row=load(conn,id,actor,True)
        if row['status']!='REJECTED':raise HTTPException(409,'Only rejected requests can be resubmitted')
        if (body.attendance_date,body.issue_type)!=(row['attendance_date'],row['issue_type']):raise HTTPException(422,'Resubmission retains original date and issue')
        if conn.execute('SELECT 1 FROM attendance_correction_requests WHERE previous_request_id=%s',(id,)).fetchone():raise HTTPException(409,'This rejected request already has a resubmission')
        return create_request(conn,actor,body,key,digest,id)

@router.get('')
def listing(status:Literal['PENDING','APPROVED','REJECTED']|None=None,branch_id:UUID|None=None,employee_id:UUID|None=None,start:date|None=None,end:date|None=None,q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id']:raise HTTPException(403,'Own requests only')
        employee_id=actor['id']
        if branch_id:raise HTTPException(403,'Employee branch filters are unavailable')
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    if start and end and start>end:raise HTTPException(422,'Invalid date range')
    with database() as conn:
        rows=conn.execute("""SELECT r.*,e.name AS employee_name,e.employee_code,b.name AS branch_name FROM attendance_correction_requests r JOIN employees e ON e.id=r.employee_id JOIN branches b ON b.id=r.branch_id
         WHERE (%s::text IS NULL OR r.status=%s) AND (%s::uuid IS NULL OR r.branch_id=%s) AND (%s::uuid IS NULL OR r.employee_id=%s)
         AND (%s::date IS NULL OR r.attendance_date>=%s) AND (%s::date IS NULL OR r.attendance_date<=%s)
         AND (strpos(lower(e.name),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0) ORDER BY r.created_at DESC,r.id LIMIT %s OFFSET %s""",(status,status,branch_id,branch_id,employee_id,employee_id,start,start,end,end,q,q,limit+1,offset)).fetchall()
        return {'records':rows[:limit],'has_more':len(rows)>limit,'server_date':organization_today(conn)}

@router.get('/events')
def events(after:int=Query(0,ge=0),actor=Depends(current_employee)):
    with database() as conn:return conn.execute('SELECT * FROM correction_events WHERE recipient_id=%s AND seq>%s ORDER BY seq LIMIT 100',(actor['id'],after)).fetchall()

@router.get('/exception-context')
def exception_context(employee_id:UUID,day:date,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        branch=branch_on(conn,employee_id,day);scope(actor,branch,employee_id);state,digest=snapshot(conn,employee_id,day);return {'attendance':state,'fingerprint':digest,'branch_id':branch}

@router.get('/audit')
def audit_history(branch_id:UUID|None=None,employee_id:UUID|None=None,start:date|None=None,end:date|None=None,q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id']:raise HTTPException(403,'Own history only')
        employee_id=actor['id']
        if branch_id:raise HTTPException(403,'Branch filters unavailable')
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:
        rows=conn.execute("""SELECT a.*,e.name AS employee_name,e.employee_code,b.name AS branch_name FROM correction_audit a JOIN employees e ON e.id=a.employee_id JOIN branches b ON b.id=a.branch_id
         WHERE (%s::uuid IS NULL OR a.branch_id=%s) AND (%s::uuid IS NULL OR a.employee_id=%s) AND (%s::date IS NULL OR a.attendance_date>=%s) AND (%s::date IS NULL OR a.attendance_date<=%s) AND (strpos(lower(e.name),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0) ORDER BY a.seq DESC LIMIT %s OFFSET %s""",(branch_id,branch_id,employee_id,employee_id,start,start,end,end,q,q,limit+1,offset)).fetchall()
        return {'records':rows[:limit],'has_more':len(rows)>limit,'server_date':organization_today(conn)}

@router.get('/{id}')
def detail(id:UUID,actor=Depends(current_employee)):
    with database() as conn:return info(conn,load(conn,id,actor),actor)

def adjustment(conn,actor,person,branch,day,body,request=None):
    if not body.confirm:raise HTTPException(422,'Explicit attendance adjustment confirmation required')
    today=organization_today(conn)
    if day>today:raise HTTPException(422,'Future attendance cannot be corrected')
    unpaid_period(conn,person,day);state,fingerprint=snapshot(conn,person,day)
    if body.expected_fingerprint!=fingerprint:raise HTTPException(409,'Attendance changed. Reload the evidence before approving')
    new={key:state.get(key) for key in ('shift_start_at','shift_end_at','shift_label','late_status')}
    if body.outcome=='TIMES':
        start=body.punch_in;end=body.punch_out
        if not start or not end or end<=start or end>server_clock(conn):raise HTTPException(422,'Supply explicit verified administrative start/end times in order, no later than now')
        zone=ZoneInfo(state['timezone'])
        if start.astimezone(zone).date() not in (day,day+timedelta(days=1)):raise HTTPException(422,'Start time must belong to this attendance day or its overnight continuation')
        if start.astimezone(zone).date()!=day and not(new.get('shift_start_at') and new.get('shift_end_at') and datetime.fromisoformat(new['shift_start_at'])<=start<datetime.fromisoformat(new['shift_end_at'])):raise HTTPException(422,'Next-day start requires the historical overnight shift')
        us=micros(end-start);shift=datetime.fromisoformat(new['shift_start_at']) if new.get('shift_start_at') else None
        new.update(state='COMPLETED',punched_in_at=start,punched_out_at=end,working_duration_microseconds=us,payable_duration_microseconds=min(us,28800000000),working_duration_seconds=us/1000000,payable_duration_seconds=min(us,28800000000)/1000000,late_status='SHIFT_NOT_ASSIGNED' if not shift else 'LATE' if start>shift else 'ON_TIME')
    else:
        if body.punch_in or body.punch_out:raise HTTPException(422,'Manual outcomes must not invent punch timestamps')
        pay={'FULL_DAY':28800000000,'HALF_DAY':14400000000,'LEAVE':0}[body.outcome]
        new.update(state=body.outcome,punched_in_at=None,punched_out_at=None,working_duration_microseconds=None,working_duration_seconds=None,payable_duration_microseconds=pay,payable_duration_seconds=pay/1000000,late_status='NOT_APPLICABLE',manual_status=body.outcome)
    row=conn.execute('INSERT INTO attendance_adjustments(request_id,employee_id,branch_id,attendance_date,actor_id,actor_role,reason,prior_state,new_state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(request,person,branch,day,actor['id'],actor['role'],body.reason,Jsonb(state),Jsonb(jsonable_encoder(new)))).fetchone()
    conn.execute("UPDATE attendance SET administratively_closed=true WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%s AND punched_out_at IS NULL AND NOT administratively_closed",(person,day))
    audit(conn,actor,person,branch,day,'ADJUSTED',{'adjustment_id':row['id'],'prior_state':state,'new_state':new,'reason':body.reason},request)
    return row

@router.post('/{id}/approve')
def approve(id:UUID,body:Decision,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        write(conn,actor);row=load(conn,id,actor,True);employee(conn,row['employee_id']);digest,old=receipt(conn,actor,key,body.model_dump(mode='json'),'approve:'+str(id))
        if old:return old
        if row['status']!='PENDING' or row['revision']!=body.expected_revision:raise HTTPException(409,'Request already reviewed or revision changed')
        branch=branch_on(conn,row['employee_id'],row['attendance_date'])
        if branch!=row['branch_id']:raise HTTPException(409,'Historical branch association changed; reconciliation required')
        changed=adjustment(conn,actor,row['employee_id'],branch,row['attendance_date'],body,id)
        decision=conn.execute("UPDATE attendance_correction_requests SET status='APPROVED',reviewed_at=clock_timestamp(),reviewed_by=%s,reviewer_role=%s,revision=revision+1 WHERE id=%s RETURNING *",(actor['id'],actor['role'],id)).fetchone();audit(conn,actor,row['employee_id'],branch,row['attendance_date'],'APPROVED',{'adjustment_id':changed['id'],'decision':decision},id);notify(conn,decision,'APPROVED');return recorded(conn,actor,key,digest,{'request':decision,'adjustment':changed})

@router.post('/{id}/reject')
def reject(id:UUID,body:Reject,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    if not body.confirm:raise HTTPException(422,'Confirm rejection')
    with database() as conn:
        write(conn,actor);row=load(conn,id,actor,True);employee(conn,row['employee_id']);digest,old=receipt(conn,actor,key,body.model_dump(mode='json'),'reject:'+str(id))
        if old:return old
        if row['status']!='PENDING' or row['revision']!=body.expected_revision:raise HTTPException(409,'Request already reviewed or revision changed')
        unpaid_period(conn,row['employee_id'],row['attendance_date'])
        result=conn.execute("UPDATE attendance_correction_requests SET status='REJECTED',reviewed_at=clock_timestamp(),reviewed_by=%s,reviewer_role=%s,rejection_reason=%s,revision=revision+1 WHERE id=%s RETURNING *",(actor['id'],actor['role'],body.reason,id)).fetchone();audit(conn,actor,row['employee_id'],row['branch_id'],row['attendance_date'],'REJECTED',{'reason':body.reason},id);notify(conn,result,'REJECTED');return recorded(conn,actor,key,digest,result)

@router.post('/exception')
def exceptional(body:ExceptionAdjustment,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        write(conn,actor);employee(conn,body.employee_id);branch=branch_on(conn,body.employee_id,body.attendance_date);scope(actor,branch,body.employee_id);digest,old=receipt(conn,actor,key,body.model_dump(mode='json'),'exception')
        if old:return old
        result=adjustment(conn,actor,body.employee_id,branch,body.attendance_date,body)
        conn.execute('INSERT INTO correction_events(event_key,recipient_id,branch_id,kind) VALUES(%s,%s,%s,%s)',('adjustment:'+str(result['id']),body.employee_id,branch,'ADMINISTRATIVE_ADJUSTMENT'))
        return recorded(conn,actor,key,digest,result)
