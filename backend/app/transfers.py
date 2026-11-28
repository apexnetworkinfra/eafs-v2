"""Step 7: branch transfers (Manager only), switched on in Settings. History is kept.

A transfer moves an employee to another branch from a date (today or later). Past days stay with
the old branch (correction_policy.branch_on reads this history); the employee's current branch
changes on the effective date (today: at once; later: the delivery worker applies it).
"""
from datetime import date
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin
from .authorization import require_branch
from .correction_policy import organization_today,branch_on

router=APIRouter(prefix='/api/v1/branch-transfers',tags=['branch transfers'])

class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Transfer(Model):
    employee_id:UUID
    to_branch_id:UUID
    effective_from:date
    reason:str=Field(min_length=1,max_length=1000)
class Cancel(Model):
    reason:str=Field(default='',max_length=1000)

def apply_due(conn):
    """Moves employees whose transfer date has come. Returns how many moved."""
    today=organization_today(conn);moved=0
    for t in conn.execute('SELECT * FROM branch_transfers WHERE applied_at IS NULL AND cancelled_at IS NULL AND effective_from<=%s ORDER BY effective_from,seq FOR UPDATE SKIP LOCKED',(today,)).fetchall():
        conn.execute('UPDATE employees SET branch_id=%s WHERE id=%s',(t['to_branch_id'],t['employee_id']))
        conn.execute('UPDATE branch_transfers SET applied_at=clock_timestamp() WHERE id=%s',(t['id'],))
        audit(conn,t['created_by'],'BRANCH_TRANSFER_APPLIED',t['id']);moved+=1
    return moved

def apply_due_now():
    with database() as conn:return apply_due(conn)

def manager(conn,actor):
    if actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager can transfer employees')
    lock_identity(conn);require_live_admin(conn,actor)

def enabled(conn):
    from .settings import get
    if not get(conn,'attendance')['branch_transfers_enabled']:raise HTTPException(409,'Branch transfers are off. The Manager can turn them on in Settings.')

SELECT="""SELECT t.*,e.name AS employee_name,e.employee_code,f.name AS from_branch_name,b.name AS to_branch_name,c.name AS created_by_name,
 CASE WHEN t.cancelled_at IS NOT NULL THEN 'CANCELLED' WHEN t.applied_at IS NOT NULL THEN 'DONE' ELSE 'SCHEDULED' END AS status
 FROM branch_transfers t JOIN employees e ON e.id=t.employee_id JOIN branches f ON f.id=t.from_branch_id JOIN branches b ON b.id=t.to_branch_id JOIN employees c ON c.id=t.created_by"""

@router.get('')
def listing(employee_id:UUID|None=None,q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager can see transfers')
    with database() as conn:
        require_live_admin(conn,actor);apply_due(conn)
        from .settings import get
        rows=conn.execute(SELECT+""" WHERE (%s::uuid IS NULL OR t.employee_id=%s) AND (strpos(lower(e.name),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0)
          ORDER BY t.effective_from DESC,t.seq DESC LIMIT %s OFFSET %s""",(employee_id,employee_id,q.strip(),q.strip(),limit+1,offset)).fetchall()
        return jsonable_encoder({'records':rows[:limit],'has_more':len(rows)>limit,'enabled':get(conn,'attendance')['branch_transfers_enabled'],'server_date':organization_today(conn)})

@router.post('',status_code=201)
def create(body:Transfer,actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor);enabled(conn);apply_due(conn)
        person=conn.execute("SELECT id,branch_id,active,role FROM employees WHERE id=%s FOR UPDATE",(body.employee_id,)).fetchone()
        if not person or person['role']!='EMPLOYEE':raise HTTPException(404,'Employee unavailable')
        if not person['active']:raise HTTPException(409,'Inactive employees cannot be transferred.')
        require_branch(conn,body.to_branch_id)
        today=organization_today(conn)
        if body.effective_from<today:raise HTTPException(422,'The transfer date must be today or later. Past days stay with the old branch.')
        if (body.effective_from-today).days>366:raise HTTPException(422,'Choose a date within the next year.')
        if conn.execute('SELECT 1 FROM branch_transfers WHERE employee_id=%s AND applied_at IS NULL AND cancelled_at IS NULL',(body.employee_id,)).fetchone():
            raise HTTPException(409,'This employee already has a scheduled transfer. Cancel it first.')
        source=branch_on(conn,body.employee_id,body.effective_from)
        if source==body.to_branch_id:raise HTTPException(422,'The employee is already in that branch on that date.')
        row=conn.execute('INSERT INTO branch_transfers(employee_id,from_branch_id,to_branch_id,effective_from,reason,created_by) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id',
            (body.employee_id,source,body.to_branch_id,body.effective_from,body.reason,actor['id'])).fetchone()
        audit(conn,actor['id'],'BRANCH_TRANSFER_SCHEDULED',row['id']);apply_due(conn)
        return jsonable_encoder(conn.execute(SELECT+' WHERE t.id=%s',(row['id'],)).fetchone())

@router.post('/{id}/cancel')
def cancel(id:UUID,body:Cancel|None=None,actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor)
        row=conn.execute('SELECT * FROM branch_transfers WHERE id=%s FOR UPDATE',(id,)).fetchone()
        if not row:raise HTTPException(404,'Transfer unavailable')
        if row['applied_at'] or row['cancelled_at']:raise HTTPException(409,'Only a scheduled transfer can be cancelled. To move back, make a new transfer.')
        conn.execute('UPDATE branch_transfers SET cancelled_at=clock_timestamp(),cancelled_by=%s WHERE id=%s',(actor['id'],id))
        audit(conn,actor['id'],'BRANCH_TRANSFER_CANCELLED',id)
        return jsonable_encoder(conn.execute(SELECT+' WHERE t.id=%s',(id,)).fetchone())
