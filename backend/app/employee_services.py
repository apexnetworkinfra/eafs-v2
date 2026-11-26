"""Admin employee service summaries, distinct from approved customer reports."""
from datetime import date,datetime,timezone
from uuid import UUID
from fastapi import APIRouter,Depends
from fastapi.responses import Response
from .db import database
from .authorization import employee_scope,clause,call_branch_sql
from .security import current_employee
from .tasks import live,fail

router=APIRouter(prefix='/api/v1/employees',tags=['employee services'])

def validate_range(start,end):
    if start and end and start>end:fail(422,'Start date must not follow end date')

def participation(conn,employee_id,ids):
    result={}
    if ids:
        for row in conn.execute('''SELECT id,call_id,responsibility,assigned_at,accepted_at,ended_at
          FROM assignments WHERE engineer_id=%s AND call_id=ANY(%s) ORDER BY assigned_at,id''',(employee_id,ids)).fetchall():
            result.setdefault(row['call_id'],[]).append(row)
    return result

@router.get('/{employee_id}/service-summary.pdf')
def summary(employee_id: UUID,start: date|None=None,end: date|None=None,actor=Depends(current_employee)):
    validate_range(start,end)
    with database() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='8s'")
        user=live(conn,actor,admin=True)
        employee_scope(conn,user,employee_id)
        scoped,args=clause(user,call_branch_sql())
        employee=conn.execute('SELECT id,name,COALESCE((SELECT name FROM branches WHERE branches.id=employees.branch_id),home_branch) AS home_branch FROM employees WHERE id=%s',(employee_id,)).fetchone()
        if not employee:fail(404,'Employee not found')
        calls=conn.execute(f'''SELECT c.* FROM service_calls c WHERE ({scoped}) AND EXISTS
          (SELECT 1 FROM assignments a WHERE a.call_id=c.id AND a.engineer_id=%s)
          AND (%s::date IS NULL OR assignment_date>=%s) AND (%s::date IS NULL OR assignment_date<=%s)
          ORDER BY assignment_date DESC,c.id LIMIT 5001''',(*args,employee_id,start,start,end,end)).fetchall()
        if len(calls)>5000:fail(413,'Select a narrower date range for this export')
        ids=[c['id'] for c in calls];history=participation(conn,employee_id,ids)
        work={}
        if ids:
            for row in conn.execute('''SELECT a.call_id,a.responsibility,w.work_performed,w.findings,w.remarks,
              w.pending_issues,w.on_hold_reason,w.created_at FROM work_updates w JOIN assignments a ON a.id=w.assignment_id
              WHERE a.engineer_id=%s AND a.call_id=ANY(%s) ORDER BY w.created_at,w.id''',(employee_id,ids)).fetchall():
                work.setdefault(row['call_id'],[]).append(row)
        for call in calls:
            call['participation']=history.get(call['id'],[]);call['employee_work']=work.get(call['id'],[])
    from .report_pdf import generate_employee_summary
    try:payload=generate_employee_summary(employee,calls,start,end,datetime.now(timezone.utc))
    except Exception:
        fail(503,'Employee summary could not be generated. Please retry.')
    return Response(payload,media_type='application/pdf',headers={
        'Content-Disposition':f'attachment; filename="employee-{employee_id}-service-summary.pdf"','Cache-Control':'no-store'})
