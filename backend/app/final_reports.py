"""Scoped report hub, reusing existing authorities and exporters."""
import io,json
from datetime import date,timedelta
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,Query,HTTPException,Response
from .db import database
from .security import admin
from .tasks import live
from .attendance_management import check_scope,daily_data,summary,export as attendance_export
from .shifts import schedule_rows
from . import corrections,simple_reports,payroll
router=APIRouter(prefix='/api/v1/final-reports',tags=['final reports'])
Kind=Literal['employees','attendance','shifts','corrections','services','payroll']
COLUMNS={
 'employees':['name','employee_code','branch_name','role','active'],
 'attendance':['date','employee_name','employee_code','branch_name','state','late_status','punched_in_at','punched_out_at','working_duration_microseconds','payable_duration_microseconds'],
 'shifts':['date','employee_name','employee_code','branch_name','kind','label','starts_at','ends_at','timezone'],
 'corrections':['id','employee_name','employee_code','branch_name','attendance_date','issue_type','status','created_at','reviewed_at'],
 'services':['reference','employee_name','employee_code','branch_name','service_date','resolution_status','issue','resolution','next_visit'],
 'payroll':['employee_name','employee_code','branch_name','period','status','earnings','adjustments','final_amount','paid_at']}

def data(kind,start,end,branch_id,employee_id,status,q,offset,limit,actor):
    if end<start or (end-start).days>30:raise HTTPException(422,'Choose at most 31 days; use existing dedicated reports for longer ranges')
    if kind=='payroll' and actor['role']!='MANAGER':raise HTTPException(403,'Manager-only payroll reports')
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrative reports only')
    rows=[]
    with database() as conn:
        conn.execute("SET LOCAL statement_timeout='15s'");actor=live(conn,actor,admin=True);branch_id=check_scope(actor,branch_id)
        if kind=='employees':
            if status not in ('','ACTIVE','INACTIVE'):raise HTTPException(422,'Use ACTIVE or INACTIVE')
            rows=conn.execute("SELECT e.name,e.employee_code,b.name AS branch_name,e.role,e.active,e.id FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE (%s::uuid IS NULL OR e.branch_id=%s) AND (%s::uuid IS NULL OR e.id=%s) AND (%s='' OR e.active=(%s='ACTIVE')) AND (strpos(lower(e.name),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0) ORDER BY lower(e.name),e.id LIMIT %s OFFSET %s",(branch_id,branch_id,employee_id,employee_id,status,status,q,q,limit+1,offset)).fetchall()
        elif kind=='attendance':
            if status not in ('','OPEN','COMPLETED','LATE','FULL_DAY','HALF_DAY','LEAVE','ABSENT','NO_ATTENDANCE','HOLIDAY','WEEKLY_OFF'):raise HTTPException(422,'Invalid attendance status')
            day=start;total=0
            while day<=end:
                part=daily_data(conn,actor,day,branch_id,q,employee_id,False)
                rows.extend(r for r in part if not status or (r['late_status']=='LATE' if status=='LATE' else r['state']==status));day+=timedelta(days=1)
                if len(rows)>10000:raise HTTPException(413,'Narrow the attendance filters')
            rows=rows[offset:offset+limit+1]
        elif kind=='shifts':
            if status not in ('','SHIFT','NO_SHIFT','HOLIDAY','WEEKLY_OFF'):raise HTTPException(422,'Invalid schedule status')
            # Scoped joins, no private employee documents or raw attendance evidence.
            people=conn.execute("SELECT id,name,employee_code FROM employees WHERE active AND role='EMPLOYEE' AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR id=%s) AND (strpos(lower(name),lower(%s))>0 OR strpos(lower(COALESCE(employee_code,'')),lower(%s))>0) ORDER BY lower(name),id LIMIT 501",(branch_id,branch_id,employee_id,employee_id,q,q)).fetchall()
            if len(people)>500:raise HTTPException(413,'Select a branch or employee')
            for person in people:
                schedules=schedule_rows(conn,actor,start,end,person['id'],branch_id,0,1)['records']
                for p in schedules:
                    for day in p['days']:
                        if status and day['kind']!=status:continue
                        a=day['assignment'] or {};rows.append(dict(date=day['date'],employee_name=p['name'],employee_code=p['employee_code'],branch_name=p['branch_name'],kind=day['kind'],label=a.get('label',''),starts_at=a.get('starts_at'),ends_at=a.get('ends_at'),timezone=a.get('timezone')))
            rows=rows[offset:offset+limit+1]
        elif kind=='corrections':
            if status not in ('','PENDING','APPROVED','REJECTED'):raise HTTPException(422,'Invalid correction status')
            rows=conn.execute("SELECT r.id,e.name AS employee_name,e.employee_code,b.name AS branch_name,r.attendance_date,r.issue_type,r.status,r.created_at,r.reviewed_at FROM attendance_correction_requests r JOIN employees e ON e.id=r.employee_id JOIN branches b ON b.id=r.branch_id WHERE (%s::uuid IS NULL OR r.branch_id=%s) AND (%s::uuid IS NULL OR r.employee_id=%s) AND r.attendance_date BETWEEN %s AND %s AND (%s='' OR r.status=%s) AND (strpos(lower(e.name),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0) ORDER BY r.created_at DESC,r.id LIMIT %s OFFSET %s",(branch_id,branch_id,employee_id,employee_id,start,end,status,status,q,q,limit+1,offset)).fetchall()
        elif kind=='services':
            if status not in ('','RESOLVED','NOT_RESOLVED'):raise HTTPException(422,'Invalid resolution status')
            condition,args=simple_reports.where(actor,employee_id,start,end,status or None,branch_id,q)
            rows=conn.execute(f'SELECT {simple_reports.PUBLIC} FROM simple_service_reports r WHERE {condition} ORDER BY r.service_date DESC,r.id LIMIT %s OFFSET %s',(*args,limit+1,offset)).fetchall()
        elif kind=='payroll':
            if status not in ('','DRAFT','APPROVED','PAID'):raise HTTPException(422,'Invalid payroll status')
            values=payroll.listing(start.replace(day=1),branch_id,q,actor)
            for row in values:
                if status and row['status']!=status or employee_id and str(row['employee_id'])!=str(employee_id):continue
                emp=row['snapshot']['employee'];rows.append({**row,'employee_name':emp['name'],'employee_code':emp.get('employee_code'),'branch_name':emp.get('branch_name')})
            rows=rows[offset:offset+limit+1]
    return {'columns':COLUMNS[kind],'records':[{k:r.get(k) for k in COLUMNS[kind]} for r in rows[:limit]],'has_more':len(rows)>limit,'offset':offset,'timezone_note':'Dates use the existing organization/branch authority; instants include their timezone offset.'}

@router.get('/{kind}')
def listing(kind:Kind,start:date,end:date,branch_id:UUID|None=None,employee_id:UUID|None=None,status:str=Query('',max_length=30),q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(admin)):
    return data(kind,start,end,branch_id,employee_id,status,q,offset,limit,actor)

@router.get('/{kind}/export')
def export(kind:Kind,start:date,end:date,format:Literal['pdf','xlsx'],branch_id:UUID|None=None,employee_id:UUID|None=None,status:str=Query('',max_length=30),q:str=Query('',max_length=150),actor=Depends(admin)):
    if kind=='attendance' and not q:return attendance_export(start,end,format,branch_id,employee_id,status,False,actor)
    result=data(kind,start,end,branch_id,employee_id,status,q,0,1001,actor)
    if result['has_more'] or len(result['records'])>1000:raise HTTPException(413,'Export limit is 1000 rows; narrow filters')
    columns=result['columns'];rows=result['records'];out=io.BytesIO()
    if format=='xlsx':
        from openpyxl import Workbook
        book=Workbook();sheet=book.active;sheet.title='Grazetech Workforce';sheet.append(columns)
        for r in rows:
            sheet.append([str(r[k]) if r[k] is not None else '' for k in columns])
            for cell in sheet[sheet.max_row]:cell.data_type='s'
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=24
        book.save(out);mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        from .final_report_pdf import render
        out.write(render(kind,columns,rows,start,end));mime='application/pdf'
    return Response(out.getvalue(),media_type=mime,headers={'Content-Disposition':f'attachment; filename="Grazetech-Workforce-{kind}-{start}-{end}.{format}"'})


@router.get('/overview/summary')
def overview(branch_id:UUID|None=None,actor=Depends(admin)):
    from .correction_policy import organization_today
    with database() as conn:
        user=live(conn,actor,admin=True);branch_id=check_scope(user,branch_id);today=organization_today(conn)
        branches=conn.execute("SELECT b.id,b.name,count(e.id) FILTER(WHERE e.active AND e.role='EMPLOYEE') AS employees FROM branches b LEFT JOIN employees e ON e.branch_id=b.id WHERE (%s::uuid IS NULL OR b.id=%s) GROUP BY b.id,b.name ORDER BY lower(b.name),b.id",(branch_id,branch_id)).fetchall()
        attendance=summary(daily_data(conn,user,today,branch_id))
        corrections=conn.execute("SELECT count(*) AS n FROM attendance_correction_requests WHERE status='PENDING' AND (%s::uuid IS NULL OR branch_id=%s)",(branch_id,branch_id)).fetchone()['n']
        services=conn.execute('SELECT resolution_status,count(*) AS count FROM simple_service_reports WHERE (%s::uuid IS NULL OR branch_id=%s) GROUP BY resolution_status',(branch_id,branch_id)).fetchall()
        result={'date':today,'branches':branches,'attendance':attendance,'pending_corrections':corrections,'service_reports':services}
        if user['role']=='MANAGER':
            result['payroll']=conn.execute("SELECT status,count(*) AS count,sum(final_amount)::text AS total FROM payrolls WHERE period=%s AND (%s::uuid IS NULL OR snapshot->'employee'->>'branch_id'=%s OR EXISTS(SELECT 1 FROM jsonb_array_elements(snapshot->'days') d WHERE d->>'branch_id'=%s)) GROUP BY status",(today.replace(day=1),branch_id,str(branch_id),str(branch_id))).fetchall()
        return result
