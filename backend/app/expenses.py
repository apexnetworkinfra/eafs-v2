"""Expense claims: employees claim work costs with a bill; approved claims are reimbursed
through that month's salary (shown as a separate payslip line). A Paid month locks its claims.

Approvers follow the leave rules: Employee -> branch HR/Admin or the Manager; HR/Admin -> the Manager;
the Manager's own claims are approved automatically and logged. Nobody decides their own claim.
"""
import base64,binascii,hashlib,json
from datetime import timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID,uuid4
from fastapi import APIRouter,Depends,HTTPException,Header,Query,Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin
from .attendance import live
from .correction_policy import organization_today,unpaid_period

router=APIRouter(prefix='/api/v1/expenses',tags=['expense claims'])
CATEGORIES=('TRAVEL','FUEL','FOOD','LODGING','PARTS','OTHER')
NAMES={'TRAVEL':'Travel','FUEL':'Fuel','FOOD':'Food','LODGING':'Lodging','PARTS':'Parts','OTHER':'Other'}
Category=Literal['TRAVEL','FUEL','FOOD','LODGING','PARTS','OTHER']
BILL_MAX=5*1024*1024
BACKDATE_DAYS=60

class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Claim(Model):
    claim_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    category:Category
    amount:Decimal=Field(gt=0,le=1000000,decimal_places=2)
    note:str=Field(default='',max_length=1000)
    bill_mime:Literal['image/jpeg','image/png','application/pdf']
    bill_base64:str=Field(min_length=4,max_length=7_200_000)
class Note(Model):
    note:str=Field(default='',max_length=1000)

def limits(conn):
    from .settings import get
    return {k:(Decimal(str(v)) if v not in (None,'') else None) for k,v in (get(conn,'expenses').get('limits') or {}).items()}

def month_used(conn,employee,category,day,exclude=None):
    first=day.replace(day=1);last=(first+timedelta(days=32)).replace(day=1)-timedelta(days=1)
    return conn.execute("SELECT COALESCE(sum(amount),0) AS n FROM expense_claims WHERE employee_id=%s AND category=%s AND status IN ('PENDING','APPROVED') AND claim_date BETWEEN %s AND %s AND id IS DISTINCT FROM %s",(employee,category,first,last,exclude)).fetchone()['n']

SELECT="""SELECT c.id,c.employee_id,c.branch_id,c.claim_date,c.category,c.amount,c.note,c.bill_mime,c.over_limit,c.status,c.created_at,
 e.name AS employee_name,e.employee_code,e.role AS employee_role,b.name AS branch_name,
 d.kind AS decision,d.note AS decision_note,d.created_at AS decided_at,p.name AS decided_by_name
 FROM expense_claims c JOIN employees e ON e.id=c.employee_id LEFT JOIN branches b ON b.id=c.branch_id
 LEFT JOIN LATERAL(SELECT * FROM expense_claim_events x WHERE x.claim_id=c.id AND x.kind<>'SUBMITTED' ORDER BY x.seq DESC LIMIT 1) d ON true
 LEFT JOIN employees p ON p.id=d.actor_id"""

def load(conn,id,actor,lock=False):
    if lock:conn.execute('SELECT id FROM expense_claims WHERE id=%s FOR UPDATE',(id,))
    row=conn.execute(SELECT+' WHERE c.id=%s',(id,)).fetchone()
    if not row or actor['role']=='EMPLOYEE' and row['employee_id']!=actor['id'] or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Expense claim unavailable')
    return row

def view(conn,row):
    out=dict(row);out['category_name']=NAMES[row['category']]
    limit=limits(conn).get(row['category'])
    if limit is not None:
        out['monthly_limit']=limit;out['month_total']=month_used(conn,row['employee_id'],row['category'],row['claim_date'])
    return out

def event(conn,row,kind,actor,note=''):
    conn.execute('INSERT INTO expense_claim_events(claim_id,kind,actor_id,actor_role,note) VALUES(%s,%s,%s,%s,%s)',(row['id'],kind,actor['id'],actor['role'],note))

def notify(conn,row,kind):
    stamp=conn.execute('SELECT clock_timestamp() AS t').fetchone()['t']
    role=conn.execute('SELECT role FROM employees WHERE id=%s',(row['employee_id'],)).fetchone()['role']
    if kind=='SUBMITTED':
        for p in conn.execute("SELECT id FROM employees WHERE active AND id<>%s AND (role='MANAGER' OR role='LOCATION_ADMIN' AND branch_id=%s AND %s='EMPLOYEE')",(row['employee_id'],row['branch_id'],role)).fetchall():
            conn.execute("SELECT notify_user(%s,'EXPENSE_SUBMITTED',%s,'Expenses',%s,'MANAGEMENT',%s,%s)",(p['id'],row['id'],f"expense:{row['id']}:SUBMITTED",row['branch_id'],stamp))
    else:
        conn.execute("SELECT notify_user(%s,%s,%s,'Expenses',%s,%s,%s,%s)",(row['employee_id'],'EXPENSE_'+kind,row['id'],f"expense:{row['id']}:{kind}",'EMPLOYEE' if role=='EMPLOYEE' else 'MANAGEMENT',row['branch_id'],stamp))

def describe(row,name=None):
    """'Priya claimed ₹ 450.00 Fuel (28 Nov)' / '₹ 450.00 Fuel (28 Nov)'."""
    d=row['claim_date'];text=f"₹ {row['amount']} {NAMES[row['category']]} ({d.day} {d.strftime('%b')})"
    return f"{name} claimed {text}" if name else text

def approved_for(conn,employee,start,end):
    """Approved claims in a salary month (payroll_source adds them as reimbursement)."""
    return conn.execute("SELECT id,claim_date,category,amount FROM expense_claims WHERE employee_id=%s AND status='APPROVED' AND claim_date BETWEEN %s AND %s ORDER BY claim_date,id",(employee,start,end)).fetchall()

@router.post('',status_code=201)
def submit(body:Claim,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    from datetime import date
    from .joining import clean_upload,encrypt
    digest=hashlib.sha256(json.dumps(jsonable_encoder(body.model_dump(mode='json')),sort_keys=True).encode()).hexdigest()
    try:raw=base64.b64decode(body.bill_base64,validate=True)
    except (binascii.Error,ValueError):raise HTTPException(422,'The bill file could not be read. Attach it again.')
    if not raw or len(raw)>BILL_MAX:raise HTTPException(413,'The bill must be at most 5 MB.')
    try:day=date.fromisoformat(body.claim_date)
    except ValueError:raise HTTPException(422,'Choose a valid date.')
    with database() as conn:
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));person=live(conn,actor)
        old=conn.execute('SELECT id,fingerprint FROM expense_claims WHERE employee_id=%s AND request_key=%s',(person['id'],key)).fetchone()
        if old:
            if old['fingerprint']!=digest:raise HTTPException(409,'This request key was already used for a different claim')
            return jsonable_encoder(view(conn,load(conn,old['id'],actor)))
        if not person['branch_id'] and person['role']!='MANAGER':raise HTTPException(422,'Your branch is not set. Ask HR to assign your branch first.')
        today=organization_today(conn)
        if day>today:raise HTTPException(422,'The expense date cannot be in the future.')
        if day<today-timedelta(days=BACKDATE_DAYS):raise HTTPException(422,f'Claims must be sent within {BACKDATE_DAYS} days of the expense.')
        if conn.execute('SELECT 1 FROM payroll_period_locks WHERE employee_id=%s AND period=%s AND paid_at IS NOT NULL',(person['id'],day.replace(day=1))).fetchone():
            raise HTTPException(409,'Salary for that month is already Paid, so it cannot include new claims. Ask HR.')
        bill,mime=clean_upload(raw,body.bill_mime,True)
        limit=limits(conn).get(body.category);over=limit is not None and month_used(conn,person['id'],body.category,day)+body.amount>limit
        id=uuid4()
        row=conn.execute('INSERT INTO expense_claims(id,employee_id,branch_id,claim_date,category,amount,note,bill_mime,bill_content,bill_sha256,over_limit,request_key,fingerprint) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
            (id,person['id'],person['branch_id'],day,body.category,body.amount,body.note,mime,encrypt(bill,id),hashlib.sha256(bill).hexdigest(),over,key,digest)).fetchone()
        event(conn,row,'SUBMITTED',person)
        if person['role']=='MANAGER':
            unpaid_period(conn,person['id'],day)
            conn.execute("UPDATE expense_claims SET status='APPROVED' WHERE id=%s",(id,))
            event(conn,row,'APPROVED',person,'Approved automatically: Manager claim');audit(conn,person['id'],'EXPENSE_AUTO_APPROVED',id)
        else:notify(conn,row,'SUBMITTED')
        return jsonable_encoder(view(conn,load(conn,id,actor)))

@router.get('')
def listing(status:Literal['PENDING','APPROVED','REJECTED','CANCELLED']|None=None,category:Category|None=None,branch_id:UUID|None=None,employee_id:UUID|None=None,
    start:str|None=Query(None,pattern=r'^\d{4}-\d{2}-\d{2}$'),end:str|None=Query(None,pattern=r'^\d{4}-\d{2}-\d{2}$'),q:str=Query('',max_length=150),
    offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id'] or branch_id:raise HTTPException(403,'Own claims only')
        employee_id=actor['id']
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:
        if actor['role']=='EMPLOYEE':live(conn,actor)
        else:require_live_admin(conn,actor)
        args={'status':status,'category':category,'branch':branch_id,'employee':employee_id,'start':start,'end':end,'q':q.strip(),'limit':limit+1,'offset':offset}
        rows=conn.execute(SELECT+""" WHERE (%(status)s::text IS NULL OR c.status=%(status)s) AND (%(category)s::text IS NULL OR c.category=%(category)s)
          AND (%(branch)s::uuid IS NULL OR c.branch_id=%(branch)s) AND (%(employee)s::uuid IS NULL OR c.employee_id=%(employee)s)
          AND (%(start)s::date IS NULL OR c.claim_date>=%(start)s::date) AND (%(end)s::date IS NULL OR c.claim_date<=%(end)s::date)
          AND (strpos(lower(e.name),lower(%(q)s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%(q)s))>0)
          ORDER BY CASE WHEN c.status='PENDING' THEN 0 ELSE 1 END,c.created_at DESC,c.id LIMIT %(limit)s OFFSET %(offset)s""",args).fetchall()
        pending=conn.execute("SELECT count(*) AS n,COALESCE(sum(amount),0) AS amount FROM expense_claims WHERE status='PENDING' AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR employee_id=%s)",(branch_id,branch_id,employee_id,employee_id)).fetchone()
        return jsonable_encoder({'records':[view(conn,r) for r in rows[:limit]],'has_more':len(rows)>limit,'pending_count':pending['n'],'pending_amount':pending['amount'],'limits':limits(conn)})

@router.get('/{id}')
def detail(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        row=load(conn,id,actor)
        events=conn.execute('SELECT x.*,e.name AS actor_name FROM expense_claim_events x JOIN employees e ON e.id=x.actor_id WHERE x.claim_id=%s ORDER BY x.seq',(id,)).fetchall()
        return jsonable_encoder({**view(conn,row),'events':events})

@router.get('/{id}/bill')
def bill(id:UUID,actor=Depends(current_employee)):
    from .joining import decrypt
    with database() as conn:
        load(conn,id,actor);row=conn.execute('SELECT bill_content,bill_mime,bill_sha256 FROM expense_claims WHERE id=%s',(id,)).fetchone()
        data=decrypt(row['bill_content'],id)
        if hashlib.sha256(data).hexdigest()!=row['bill_sha256']:raise HTTPException(503,'Bill verification failed')
        return Response(data,media_type=row['bill_mime'],headers={'Content-Disposition':f'inline; filename="bill-{id}.{"pdf" if row["bill_mime"]=="application/pdf" else "jpg"}"'})

def decide(id,actor,status,kind,note,own=False):
    with database() as conn:
        row=load(conn,id,actor,lock=True);mine=row['employee_id']==actor['id']
        if mine and not own:raise HTTPException(403,'You cannot decide your own claim')
        if mine:conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
        else:
            if actor['role']=='EMPLOYEE':raise HTTPException(403,'Only HR/Admin or the Manager can decide claims')
            lock_identity(conn);require_live_admin(conn,actor)
            if row['employee_role']!='EMPLOYEE' and actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager decides HR/Admin claims')
        if row['status']!='PENDING':raise HTTPException(409,f"This claim is already {row['status'].lower()}.")
        unpaid_period(conn,row['employee_id'],row['claim_date'])
        conn.execute('UPDATE expense_claims SET status=%s WHERE id=%s',(status,id))
        event(conn,row,kind,actor,note)
        if not mine:notify(conn,row,kind);audit(conn,actor['id'],'EXPENSE_'+kind,id)
        return jsonable_encoder(view(conn,load(conn,id,actor)))

@router.post('/{id}/approve')
def approve(id:UUID,body:Note|None=None,actor=Depends(current_employee)):return decide(id,actor,'APPROVED','APPROVED',(body or Note()).note)

@router.post('/{id}/reject')
def reject(id:UUID,body:Note,actor=Depends(current_employee)):
    if not body.note:raise HTTPException(422,'Add a note telling the employee why the claim is rejected.')
    return decide(id,actor,'REJECTED','REJECTED',body.note)

@router.post('/{id}/cancel')
def cancel(id:UUID,body:Note|None=None,actor=Depends(current_employee)):
    with database() as conn:
        if load(conn,id,actor)['employee_id']!=actor['id']:raise HTTPException(403,'Only the person who claimed can cancel; reject it instead')
    return decide(id,actor,'CANCELLED','CANCELLED',(body or Note()).note,own=True)
