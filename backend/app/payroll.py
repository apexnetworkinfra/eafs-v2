"""Manager-only salary management, shared attendance locks, private Paid PDFs."""
import hashlib
import psycopg
from datetime import date
from decimal import Decimal
from uuid import UUID,uuid5
from fastapi import APIRouter,Depends,HTTPException,Query,Response
from pydantic import BaseModel,ConfigDict,Field
from psycopg.types.json import Jsonb
from .db import database
from .security import current_employee
from .identity import lock_identity,require_live_admin
from .correction_policy import unpaid_period,organization_today
from .payroll_source import calculate,digest,encode,month_end
from .payroll_calculation import money
router=APIRouter(prefix='/api/v1/payroll',tags=['payroll'])
def manager(actor=Depends(current_employee)):
    if actor['role']!='MANAGER':raise HTTPException(403,'Manager-only payroll access')
    return actor

def guard(conn,actor):
    lock_identity(conn);require_live_admin(conn,actor)
    if actor['role']!='MANAGER':raise HTTPException(403,'Manager-only payroll access')
def audit(conn,actor,event,detail,payroll=None):conn.execute('INSERT INTO payroll_audit(payroll_id,actor_id,event,detail) VALUES(%s,%s,%s,%s)',(payroll,actor['id'],event,Jsonb(encode(detail))))
class Input(BaseModel):model_config=ConfigDict(extra='forbid')
class Rate(Input):
    daily_rate:Decimal=Field(ge=0,le=1000000,decimal_places=2)
    effective_from:date
    reason:str=Field(min_length=1,max_length=2000)
class Policy(Input):
    weekly_off_paid:bool
    holiday_paid:bool
    overlap_confirmed:bool
    effective_from:date
    reason:str=Field(min_length=1,max_length=2000)
class Generate(Input):
    period:date
    branch_id:UUID|None=None
class Command(Input):
    operation_key:UUID
    revision:int=Field(ge=1)
    confirm_payment:bool=False
    payment_reference:str=Field(default='',max_length=100)  # bank / UPI reference when marking Paid
class Adjustment(Command):
    amount:Decimal=Field(gt=0,le=1000000,decimal_places=2)
    kind:str=Field(pattern='^(ADDITION|DEDUCTION)$')
    reason:str=Field(min_length=1,max_length=2000)
class BulkItem(Input):
    id:UUID
    revision:int=Field(ge=1)
class Bulk(Input):
    operation_key:UUID
    items:list[BulkItem]=Field(min_length=1,max_length=100)
    action:str=Field(pattern='^(approve|paid)$')
    confirm_payment:bool=False
    payment_reference:str=Field(default='',max_length=100)

@router.get('/policy')
def policies(actor=Depends(manager)):
    with database() as conn:
        guard(conn,actor);rows=conn.execute('SELECT * FROM payroll_policies ORDER BY effective_from DESC,seq DESC').fetchall();today=organization_today(conn)
        return {'current':next((r for r in rows if r['effective_from']<=today),None),'history':rows,'overlap_rule':'HOLIDAY_PRECEDENCE'}
@router.post('/policy',status_code=201)
def policy(body:Policy,actor=Depends(manager)):
    if not body.overlap_confirmed:raise HTTPException(422,'Explicit confirmation of Holiday precedence required')
    if not body.reason.strip():raise HTTPException(422,'Reason required')
    with database() as conn:
        guard(conn,actor);row=conn.execute('INSERT INTO payroll_policies(weekly_off_paid,holiday_paid,overlap_confirmed,effective_from,manager_id,reason) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(body.weekly_off_paid,body.holiday_paid,True,body.effective_from,actor['id'],body.reason.strip())).fetchone();audit(conn,actor,'POLICY_CREATED',row);return encode(row)
@router.get('/rates/{employee}')
def rates(employee:UUID,actor=Depends(manager)):
    with database() as conn:
        guard(conn,actor);return encode(conn.execute('SELECT * FROM payroll_rates WHERE employee_id=%s ORDER BY effective_from DESC,seq DESC',(employee,)).fetchall())
@router.post('/rates/{employee}',status_code=201)
def rate(employee:UUID,body:Rate,actor=Depends(manager)):
    with database() as conn:
        guard(conn,actor)
        if not conn.execute("SELECT 1 FROM employees WHERE id=%s AND role='EMPLOYEE' AND active FOR UPDATE",(employee,)).fetchone():raise HTTPException(404,'Active employee unavailable')
        if not body.reason.strip():raise HTTPException(422,'Reason required')
        row=conn.execute('INSERT INTO payroll_rates(employee_id,daily_rate,effective_from,manager_id,reason) VALUES(%s,%s,%s,%s,%s) RETURNING *',(employee,body.daily_rate,body.effective_from,actor['id'],body.reason.strip())).fetchone();audit(conn,actor,'RATE_CREATED',row);return encode(row)

def adjustments(conn,id):return conn.execute('SELECT * FROM payroll_adjustments WHERE payroll_id=%s ORDER BY created_at,id',(id,)).fetchall()
def detail(conn,id):
    row=conn.execute('SELECT * FROM payrolls WHERE id=%s',(id,)).fetchone()
    if not row:raise HTTPException(404,'Payroll unavailable')
    row['adjustment_history']=adjustments(conn,id);return encode(row)

def reimbursement(snapshot):return Decimal(str(snapshot.get('reimbursement_total') or '0'))

def recalculate(conn,row):
    snapshot=calculate(conn,row['employee_id'],row['period']);values=adjustments(conn,row['id']);adjustment=sum((v['amount'] if v['kind']=='ADDITION' else -v['amount'] for v in values),Decimal(0));final=money(Decimal(snapshot['earnings'])+reimbursement(snapshot)+adjustment)
    source_hash=digest(snapshot)
    if final<0:snapshot['issues'].append('Deductions exceed earnings; reverse adjustment before approval')
    return conn.execute("UPDATE payrolls SET snapshot=%s,source_hash=%s,earnings=%s,adjustments=%s,final_amount=%s,status='DRAFT',approved_by=NULL,approved_at=NULL,revision=revision+1,updated_at=clock_timestamp() WHERE id=%s RETURNING *",(Jsonb(snapshot),source_hash,snapshot['earnings'],adjustment,final if final>=0 else None,row['id'])).fetchone()

@router.post('/generate')
def generate(body:Generate,actor=Depends(manager)):
    if body.period.day!=1:raise HTTPException(422,'Period must be the first of the month')
    results=[]
    with database() as conn:
        guard(conn,actor)
        ids=conn.execute("SELECT id FROM employees WHERE active AND role='EMPLOYEE' AND (%s::uuid IS NULL OR branch_id=%s OR id IN (SELECT employee_id FROM payroll_authoritative_attendance WHERE branch_id=%s AND attendance_date BETWEEN %s AND %s)) ORDER BY id",(body.branch_id,body.branch_id,body.branch_id,body.period,month_end(body.period))).fetchall()
        for item in ids:
            employee=item['id'];existing=conn.execute('SELECT * FROM payrolls WHERE employee_id=%s AND period=%s',(employee,body.period)).fetchone()
            if existing:results.append(existing);continue
            unpaid_period(conn,employee,body.period);snapshot=calculate(conn,employee,body.period)
            if snapshot['joining_date'] and date.fromisoformat(snapshot['joining_date'])>month_end(body.period):continue
            row=conn.execute('INSERT INTO payrolls(employee_id,period,snapshot,source_hash,earnings,final_amount,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *',(employee,body.period,Jsonb(snapshot),digest(snapshot),snapshot['earnings'],money(Decimal(snapshot['earnings'])+reimbursement(snapshot)),actor['id'])).fetchone();audit(conn,actor,'GENERATED',{},row['id']);results.append(row)
    return encode(results)
def light(row,ref):
    """One salary-run row for the review table (no day-by-day list)."""
    snap=row['snapshot'] or {};summary=snap.get('summary') or {};emp=snap.get('employee') or {}
    return {'id':row['id'],'employee_id':row['employee_id'],'name':emp.get('name'),'employee_code':emp.get('employee_code'),'branch_name':emp.get('branch_name'),
        'status':row['status'],'revision':row['revision'],'earnings':row['earnings'],'adjustments':row['adjustments'],'final_amount':row['final_amount'],
        'full_days':summary.get('full_days',0),'half_days':summary.get('half_days',0),'paid_leave_days':summary.get('paid_leave_days','0'),'lop_days':summary.get('lop_days','0'),
        'late_days':summary.get('late_days',0),'reimbursement':snap.get('reimbursement_total','0'),'payable_hours':summary.get('payable_hours'),'issues':snap.get('issues') or [],'paid_at':row.get('paid_at'),'payment_reference':ref}

@router.get('')
def listing(period:date,branch_id:UUID|None=None,q:str=Query('',max_length=150),summary:bool=False,actor=Depends(manager)):
    with database() as conn:
        guard(conn,actor)
        rows=conn.execute("SELECT * FROM payrolls WHERE period=%s AND (%s::uuid IS NULL OR snapshot->'employee'->>'branch_id'=%s OR EXISTS(SELECT 1 FROM jsonb_array_elements(snapshot->'days') d WHERE d->>'branch_id'=%s)) AND (strpos(lower(snapshot->'employee'->>'name'),lower(%s))>0 OR strpos(lower(COALESCE(snapshot->'employee'->>'employee_code','')),lower(%s))>0) ORDER BY snapshot->'employee'->>'name',id",(period,branch_id,str(branch_id),str(branch_id),q,q)).fetchall()
        if not summary:return encode(rows)
        refs={r['employee_id']:r['payment_reference'] for r in conn.execute('SELECT employee_id,payment_reference FROM payroll_period_locks WHERE period=%s',(period,))}
        items=[light(r,refs.get(r['employee_id'])) for r in rows]
        return encode({'period':period,'records':items,'totals':{'employees':len(items),'reimbursement':sum((Decimal(str(i['reimbursement'])) for i in items),Decimal(0)),'amount':sum((r['final_amount'] or 0 for r in rows),Decimal(0)),
            'attention':sum(1 for i in items if i['status']=='DRAFT' and (i['issues'] or i['final_amount'] is None)),'paid':sum(1 for i in items if i['status']=='PAID')}})
@router.get('/my-payslips')
def own(actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee payslips only')
    with database() as conn:return encode(conn.execute("SELECT id,period,final_amount,paid_at FROM payrolls WHERE employee_id=%s AND status='PAID' ORDER BY period DESC",(actor['id'],)).fetchall())

def execute(id,action,body,actor):
    request_hash=digest({'id':id,'action':action,'body':body.model_dump()})
    with database() as conn:
        guard(conn,actor)
        receipt=conn.execute('SELECT * FROM payroll_commands WHERE actor_id=%s AND operation_key=%s',(actor['id'],body.operation_key)).fetchone()
        if receipt:
            if receipt['request_hash']!=request_hash:raise HTTPException(409,'Operation key already used for another command')
            return receipt['response']
        row=conn.execute('SELECT * FROM payrolls WHERE id=%s',(id,)).fetchone()
        if not row:raise HTTPException(404,'Payroll unavailable')
        unpaid_period(conn,row['employee_id'],row['period']);row=conn.execute('SELECT * FROM payrolls WHERE id=%s FOR UPDATE',(id,)).fetchone()
        if row['revision']!=body.revision:raise HTTPException(409,'Payroll changed; refresh before retry')
        if action in ('recalculate','adjust','reopen'):
            if row['status']!='DRAFT' and not(action=='reopen' and row['status']=='APPROVED'):raise HTTPException(409,'Draft payroll required')
            if action=='adjust':
                if not body.reason.strip():raise HTTPException(422,'Adjustment reason required')
                final=row['earnings']+reimbursement(row['snapshot'])+row['adjustments']+(body.amount if body.kind=='ADDITION' else -body.amount)
                if final<0:raise HTTPException(422,'Final payable cannot be negative')
                conn.execute('INSERT INTO payroll_adjustments(payroll_id,kind,amount,reason,manager_id) VALUES(%s,%s,%s,%s,%s)',(id,body.kind,body.amount,body.reason.strip(),actor['id']))
            result=recalculate(conn,row)
        elif action in ('approve','paid'):
            if row['status']!=('DRAFT' if action=='approve' else 'APPROVED'):raise HTTPException(409,'Invalid payroll transition')
            current=calculate(conn,row['employee_id'],row['period'])
            if digest(current)!=row['source_hash']:raise HTTPException(409,'Attendance, rates or policy changed; reopen/recalculate and approve again')
            if current['issues'] or row['final_amount'] is None:raise HTTPException(409,{'message':'Payroll requires review','issues':current['issues']})
            if action=='approve':result=conn.execute("UPDATE payrolls SET status='APPROVED',approved_by=%s,approved_at=clock_timestamp(),revision=revision+1,updated_at=clock_timestamp() WHERE id=%s RETURNING *",(actor['id'],id)).fetchone()
            else:
                if not body.confirm_payment:raise HTTPException(422,'Confirm external payment before marking Paid')
                stamp=conn.execute('SELECT clock_timestamp() AS t').fetchone()['t'];frozen=encode({**row,'paid_at':stamp,'paid_by':actor['id'],'status':'PAID','adjustment_history':adjustments(conn,id)})
                from .payroll_pdf import payslip
                content=payslip(frozen)
                conn.execute('INSERT INTO payroll_payslips(payroll_id,content,sha256,snapshot) VALUES(%s,%s,%s,%s)',(id,content,hashlib.sha256(content).hexdigest(),Jsonb(frozen)))
                conn.execute('INSERT INTO payroll_period_locks(employee_id,period,paid_at,paid_by,payment_reference) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(employee_id,period) DO UPDATE SET paid_at=excluded.paid_at,paid_by=excluded.paid_by,payment_reference=excluded.payment_reference',(row['employee_id'],row['period'],stamp,actor['id'],body.payment_reference.strip() or None))
                result=conn.execute("UPDATE payrolls SET status='PAID',paid_at=%s,paid_by=%s,revision=revision+1,updated_at=%s WHERE id=%s RETURNING *",(stamp,actor['id'],stamp,id)).fetchone();conn.execute('INSERT INTO payroll_notifications(payroll_id,employee_id) VALUES(%s,%s)',(id,row['employee_id']))
        else:raise HTTPException(404,'Unsupported action')
        audit(conn,actor,action.upper(),{'revision':result['revision']},id);response=encode(result);conn.execute('INSERT INTO payroll_commands(actor_id,operation_key,request_hash,response) VALUES(%s,%s,%s,%s)',(actor['id'],body.operation_key,request_hash,Jsonb(response)));return response

@router.post('/bulk')
def bulk(body:Bulk,actor=Depends(manager)):
    results=[]
    for item in body.items:
        try:
            command=Command(operation_key=uuid5(body.operation_key,str(item.id)+':'+body.action),revision=item.revision,confirm_payment=body.confirm_payment,payment_reference=body.payment_reference);row=execute(item.id,body.action,command,actor);results.append({'id':str(item.id),'status':'SUCCESS','payroll':row})
        except HTTPException as ex:results.append({'id':str(item.id),'status':'REJECTED','detail':ex.detail})
        except psycopg.Error:results.append({'id':str(item.id),'status':'UNCONFIRMED','detail':'Database outcome unconfirmed; retry with the same operation key before taking further action'})
    return {'results':results}
@router.get('/{id}')
def get(id:UUID,actor=Depends(manager)):
    with database() as conn:guard(conn,actor);return encode(detail(conn,id))
@router.post('/{id}/adjust')
def adjust(id:UUID,body:Adjustment,actor=Depends(manager)):return execute(id,'adjust',body,actor)
@router.post('/{id}/{action}')
def command(id:UUID,action:str,body:Command,actor=Depends(manager)):return execute(id,action,body,actor)
@router.get('/{id}/payslip.pdf')
def download(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        if actor['role']=='MANAGER':guard(conn,actor)
        elif actor['role']!='EMPLOYEE':raise HTTPException(403,'Payroll access denied')
        row=conn.execute("SELECT p.employee_id,s.content,s.sha256 FROM payrolls p JOIN payroll_payslips s ON s.payroll_id=p.id WHERE p.id=%s AND p.status='PAID'",(id,)).fetchone()
        if not row or actor['role']=='EMPLOYEE' and row['employee_id']!=actor['id']:raise HTTPException(404,'Paid payslip unavailable')
        content=bytes(row['content'])
        if hashlib.sha256(content).hexdigest()!=row['sha256']:raise HTTPException(503,'Payslip verification failed')
        return Response(content,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="payslip-{id}.pdf"'})


@router.get('/exports/monthly.pdf')
def export(period:date,branch_id:UUID|None=None,q:str=Query('',max_length=150),actor=Depends(manager)):
    rows=listing(period,branch_id,q,False,actor)
    from .payroll_pdf import payroll_report
    content=payroll_report(rows,period)
    return Response(content,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="payroll-{period:%Y-%m}.pdf"'})
