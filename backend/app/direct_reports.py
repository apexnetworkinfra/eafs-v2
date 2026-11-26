"""Employee-submitted reports independent of legacy task assignments and approvals."""
from datetime import date,datetime,timezone
import hashlib,json
from uuid import UUID
from fastapi import APIRouter,Depends,Header,Query,Response
from pydantic import Field
from .db import database
from .authorization import clause,employee_scope,is_admin
from .security import current_employee,audit
from .tasks import Input,live,fail
from .employee_services import validate_range

router=APIRouter(prefix='/api/v1/direct-service-reports',tags=['direct service reports'])
PUBLIC='r.id,r.employee_id,r.employee_name,r.service_date,r.customer_site,r.service_address,r.work_description,r.submitted_at'

class DirectReport(Input):
    customer_site: str=Field(min_length=1,max_length=200)
    service_address: str=Field(min_length=1,max_length=1000)
    work_description: str=Field(min_length=1,max_length=8000)

def filters(employee_id,start,end,q):
    validate_range(start,end)
    term='%'+q.strip().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    return '''(%s::uuid IS NULL OR r.employee_id=%s) AND (%s::date IS NULL OR r.service_date>=%s)
      AND (%s::date IS NULL OR r.service_date<=%s)
      AND (r.employee_name ILIKE %s OR e.name ILIKE %s OR r.customer_site ILIKE %s)''',(employee_id,employee_id,start,start,end,end,term,term,term)

@router.post('',status_code=201)
def submit(body: DirectReport,response: Response,key: UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    fingerprint=hashlib.sha256(json.dumps(body.model_dump(),sort_keys=True).encode()).hexdigest()
    with database() as conn:
        user=live(conn,actor)
        if user['role']!='EMPLOYEE':fail(403,'Only employees may submit direct service reports')
        # Lock the employee so deactivation cannot race a successful write.
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(user['id'],))
        live(conn,actor)
        row=conn.execute('''INSERT INTO direct_service_reports(employee_id,customer_site,service_address,work_description,request_key,request_fingerprint)
          VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(employee_id,request_key) DO NOTHING RETURNING id''',
          (user['id'],body.customer_site,body.service_address,body.work_description,key,fingerprint)).fetchone()
        if row:audit(conn,user['id'],'DIRECT_SERVICE_REPORT_SUBMITTED',row['id'])
        else:response.status_code=200
        report=conn.execute(f'SELECT {PUBLIC},r.request_fingerprint FROM direct_service_reports r WHERE employee_id=%s AND request_key=%s',(user['id'],key)).fetchone()
        if report.pop('request_fingerprint')!=fingerprint:fail(409,'This request key was already used with different report data')
        return report

@router.get('')
def history(employee_id: UUID|None=None,start: date|None=None,end: date|None=None,q: str=Query('',max_length=150),
            grouped: bool=False,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=100),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor)
        if user['role']=='EMPLOYEE':
            if employee_id and employee_id!=user['id']:fail(403,'Employees may view only their own reports')
            employee_id=user['id']
        if employee_id:employee_scope(conn,user,employee_id)
        where,args=filters(employee_id,start,end,q)
        if user["role"]=="LOCATION_ADMIN":
            scoped,values=clause(user,"COALESCE(r.branch_id,e.branch_id)");where=f"({where}) AND ({scoped})";args=(*args,*values)
        order='lower(r.employee_name),r.employee_id,r.service_date DESC,r.submitted_at DESC,r.id' if grouped else 'r.service_date DESC,r.submitted_at DESC,r.id'
        rows=conn.execute(f'''SELECT {PUBLIC} FROM direct_service_reports r JOIN employees e ON e.id=r.employee_id
          WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s''',(*args,limit+1,offset)).fetchall()
        return {'records':rows[:limit],'has_more':len(rows)>limit,'offset':offset,'grouped':grouped,'synthetic_preview':__import__('os').environ.get('DASHBOARD_DATASET')=='synthetic_preview'}

@router.get('/summary')
def counts(actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,admin=True)
        scoped,args=clause(user,"COALESCE(r.branch_id,e.branch_id)")
        return conn.execute(f"SELECT count(*) AS total,count(*) FILTER(WHERE service_date=(clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date) AS today FROM direct_service_reports r JOIN employees e ON e.id=r.employee_id WHERE {scoped}",args).fetchone()

@router.get('/employees/{employee_id}/pdf')
def employee_pdf(employee_id: UUID,start: date|None=None,end: date|None=None,q: str=Query('',max_length=150),actor=Depends(current_employee)):
    with database() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');conn.execute("SET LOCAL statement_timeout='8s'")
        user=live(conn,actor,admin=True)
        employee_scope(conn,user,employee_id)
        employee=conn.execute('SELECT id,name,COALESCE((SELECT name FROM branches WHERE branches.id=employees.branch_id),home_branch) AS home_branch FROM employees WHERE id=%s',(employee_id,)).fetchone()
        if not employee:fail(404,'Employee not found')
        where,args=filters(employee_id,start,end,q)
        scoped,values=clause(user,"COALESCE(r.branch_id,e.branch_id)");where=f"({where}) AND ({scoped})";args=(*args,*values)
        rows=conn.execute(f'''SELECT {PUBLIC} FROM direct_service_reports r JOIN employees e ON e.id=r.employee_id
          WHERE {where} ORDER BY r.service_date DESC,r.submitted_at DESC,r.id LIMIT 5001''',args).fetchall()
        if len(rows)>5000:fail(413,'Choose a narrower date range for this export')
    from .report_pdf import generate_direct_summary
    try:data=generate_direct_summary(employee,rows,start,end,q,datetime.now(timezone.utc))
    except Exception:fail(503,'Service report PDF could not be generated. Please retry.')
    return Response(data,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="employee-{employee_id}-direct-service-reports.pdf"','Cache-Control':'no-store'})

@router.get('/{report_id}')
def detail(report_id: UUID,actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor)
        scoped,args=clause(user,'COALESCE(r.branch_id,e.branch_id)')
        if user['role']=='EMPLOYEE':scoped='r.employee_id=%s';args=(user['id'],)
        row=conn.execute(f'SELECT {PUBLIC} FROM direct_service_reports r JOIN employees e ON e.id=r.employee_id WHERE r.id=%s AND ({scoped})',(report_id,*args)).fetchone()
        if not row:fail(404,'Service report not found')
        return row
