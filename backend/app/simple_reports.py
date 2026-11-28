"""Module 7 independent employee reports. Legacy reports/approvals/delivery untouched."""
import hashlib,io,json,os,re,zipfile
from datetime import date
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from fastapi import APIRouter,Depends,Header,Query,Response,HTTPException,Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field
from psycopg.types.json import Jsonb
from .db import database
from .security import current_employee,audit
from .tasks import live
from .identity import lock_identity
from .authorization import require_branch
from .report_pdf import generate_simple_service_pdf
router=APIRouter(prefix='/api/v1/service-reports',tags=['independent service reports'])
Status=Literal['RESOLVED','NOT_RESOLVED']
PUBLIC='r.form_version,r.details,r.branch_address,(SELECT count(*) FROM simple_service_report_scans x WHERE x.report_id=r.id) AS signed_copies,r.id,r.reference,r.employee_id,r.employee_name,r.employee_code,r.mobile,r.email,r.branch_id,r.branch_name,r.submitted_at,r.service_date,r.organization_timezone,r.issue,r.resolution,r.next_visit,r.resolution_status'
CallType=Literal['INSTALLATION','BREAKDOWN','PREVENTIVE','SERVICE','INSPECTION','OTHER']
class Details(BaseModel):
    """Universal field-service report fields (v2). All optional except the customer name."""
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    customer_name:str=Field(min_length=1,max_length=200)
    contact_person:str=Field(default='',max_length=150)
    customer_phone:str=Field(default='',max_length=40)
    site_address:str=Field(default='',max_length=600)
    call_number:str=Field(default='',max_length=60)
    call_type:CallType='SERVICE'
    equipment:str=Field(default='',max_length=200)
    model:str=Field(default='',max_length=120)
    serial_number:str=Field(default='',max_length=120)
    time_in:str=Field(default='',pattern=r'^$|^([01][0-9]|2[0-3]):[0-5][0-9]$')
    time_out:str=Field(default='',pattern=r'^$|^([01][0-9]|2[0-3]):[0-5][0-9]$')
    parts_used:str=Field(default='',max_length=2000)
    customer_remarks:str=Field(default='',max_length=1000)
class Report(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    details:Details|None=None
    issue:str=Field(min_length=1,max_length=4000)
    resolution:str=Field(min_length=1,max_length=8000)
    next_visit:str=Field(default='',max_length=2000)
    resolution_status:Status

def clock(conn):
    zone=os.environ.get('ORGANIZATION_TIMEZONE',os.environ.get('ATTENDANCE_TIMEZONE','Asia/Kolkata'))
    try:tz=ZoneInfo(zone)
    except (ValueError,ZoneInfoNotFoundError):raise HTTPException(503,'Organization timezone is not configured')
    stamp=conn.execute('SELECT clock_timestamp() AS t').fetchone()['t'];return stamp,stamp.astimezone(tz).date(),zone

def profile(conn,actor):
    row=conn.execute('SELECT e.id,e.name,e.employee_code,e.email,e.branch_id,b.name AS branch_name,COALESCE(b.address,\'\') AS branch_address FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE e.id=%s',(actor['id'],)).fetchone()
    joining=conn.execute("SELECT id,encrypted_profile FROM joining_records WHERE employee_id=%s AND status='COMPLETE'",(actor['id'],)).fetchone();mobile=None
    if joining:
        from .joining import decrypt
        try:mobile=json.loads(decrypt(joining['encrypted_profile'],joining['id'])).get('mobile') or None
        except HTTPException:raise
        except Exception:raise HTTPException(503,'Employee contact profile could not be read securely')
        if mobile is not None and not isinstance(mobile,str):raise HTTPException(503,'Employee contact profile is invalid')
    return {**row,'mobile':mobile}

@router.get('/me/profile')
def own_profile(actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        user=live(conn,actor);return profile(conn,user)

def where(actor,employee,start,end,status,branch,q):
    if start and end and start>end:raise HTTPException(422,'End date must not precede start date')
    if actor['role']=='EMPLOYEE':
        if employee and employee!=actor['id']:raise HTTPException(403,'Own service reports only')
        employee=actor['id']
    if actor['role']=='LOCATION_ADMIN':
        if branch and branch!=actor['branch_id']:raise HTTPException(403,'Own-branch service reports only')
        branch=actor['branch_id']
    return """(%s::uuid IS NULL OR r.employee_id=%s) AND (%s::date IS NULL OR r.service_date>=%s)
     AND (%s::date IS NULL OR r.service_date<=%s) AND (%s::text IS NULL OR r.resolution_status=%s)
     AND (%s::uuid IS NULL OR r.branch_id=%s) AND (strpos(lower(r.employee_name),lower(%s))>0 OR strpos(lower(COALESCE(r.employee_code,'')),lower(%s))>0 OR strpos(lower(r.reference),lower(%s))>0 OR strpos(lower(r.issue),lower(%s))>0 OR strpos(lower(COALESCE(r.details->>'customer_name','')),lower(%s))>0)""",(employee,employee,start,start,end,end,status,status,branch,branch,q,q,q,q,q)

def event(conn,actor,kind,detail,report=None,branch=None):
    conn.execute('INSERT INTO simple_service_report_events(report_id,actor_id,actor_role,branch_id,kind,detail) VALUES(%s,%s,%s,%s,%s,%s)',(report,actor['id'],actor['role'],branch,kind,Jsonb(jsonable_encoder(detail))))

@router.post('',status_code=201)
def submit(body:Report,response:Response,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Only employees submit independent reports')
    fingerprint=hashlib.sha256(json.dumps(body.model_dump(),sort_keys=True).encode()).hexdigest()
    with database() as conn:
        lock_identity(conn);conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));user=live(conn,actor)
        old=conn.execute(f'SELECT {PUBLIC},r.request_fingerprint FROM simple_service_reports r WHERE employee_id=%s AND request_key=%s',(user['id'],key)).fetchone()
        if old:
            if old.pop('request_fingerprint')!=fingerprint:raise HTTPException(409,'Request key belongs to different report content')
            response.status_code=200;return old
        person=profile(conn,user);require_branch(conn,person['branch_id']);stamp,day,zone=clock(conn)
        row=conn.execute(f"""INSERT INTO simple_service_reports(employee_id,employee_name,employee_code,mobile,email,branch_id,branch_name,submitted_at,service_date,organization_timezone,issue,resolution,next_visit,resolution_status,request_key,request_fingerprint,form_version,details,branch_address)
         VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",(user['id'],person['name'],person['employee_code'],person['mobile'],person['email'],person['branch_id'],person['branch_name'],stamp,day,zone,body.issue,body.resolution,body.next_visit,body.resolution_status,key,fingerprint,
           2 if body.details else 1,Jsonb(body.details.model_dump() if body.details else {}),person['branch_address'])).fetchone()
        event(conn,user,'SUBMITTED',{'reference':row['reference'],'employee_code':row['employee_code'],'resolution_status':row['resolution_status']},row['id'],row['branch_id']);audit(conn,user['id'],'SIMPLE_SERVICE_REPORT_SUBMITTED',row['id'])
        row.pop('request_key');row.pop('request_fingerprint');row['signed_copies']=0;return row

@router.get('')
def listing(employee_id:UUID|None=None,start:date|None=None,end:date|None=None,status:Status|None=None,branch_id:UUID|None=None,q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor);condition,args=where(user,employee_id,start,end,status,branch_id,q);rows=conn.execute(f'SELECT {PUBLIC} FROM simple_service_reports r WHERE {condition} ORDER BY r.submitted_at DESC,r.id LIMIT %s OFFSET %s',(*args,limit+1,offset)).fetchall();_,today,zone=clock(conn)
        counts=conn.execute(f"SELECT count(*) AS total,count(*) FILTER(WHERE resolution_status='RESOLVED') AS resolved,count(*) FILTER(WHERE resolution_status='NOT_RESOLVED') AS not_resolved,count(*) FILTER(WHERE service_date=%s) AS today FROM simple_service_reports r WHERE {condition}",(today,*args)).fetchone()
        return {'records':rows[:limit],'has_more':len(rows)>limit,'summary':counts,'server_date':today,'timezone':zone,'category':'SIMPLIFIED_EMPLOYEE_REPORTS'}

@router.get('/employees')
def directory(start:date|None=None,end:date|None=None,status:Status|None=None,branch_id:UUID|None=None,q:str=Query('',max_length=150),offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        user=live(conn,actor,admin=True);condition,args=where(user,None,start,end,status,branch_id,q)
        rows=conn.execute(f"""SELECT r.employee_id,(array_agg(r.employee_name ORDER BY r.submitted_at DESC))[1] AS employee_name,(array_agg(r.employee_code ORDER BY r.submitted_at DESC))[1] AS employee_code,count(*) AS reports FROM simple_service_reports r WHERE {condition} GROUP BY r.employee_id ORDER BY lower((array_agg(r.employee_name ORDER BY r.submitted_at DESC))[1]),r.employee_id LIMIT %s OFFSET %s""",(*args,limit+1,offset)).fetchall();return {'records':rows[:limit],'has_more':len(rows)>limit}

def authorized_report(conn,id,actor):
    condition,args=where(actor,None,None,None,None,None,'');row=conn.execute(f'SELECT {PUBLIC} FROM simple_service_reports r WHERE r.id=%s AND {condition}',(id,*args)).fetchone()
    if not row:raise HTTPException(404,'Service report unavailable')
    return row

def filename(employee,day):
    key=re.sub(r'[^A-Za-z0-9_-]','_',str(employee.get('employee_code') or employee['employee_id']))[:64].strip('_') or str(employee['employee_id'])
    return key+'_ServiceReports_'+day.strftime('%Y%m%d')+'.pdf'

def pdf_bytes(rows,stamp,start=None,end=None,single=False,label='All authorized reports'):
    try:data=generate_simple_service_pdf(rows,stamp,start,end,single,label)
    except Exception:raise HTTPException(503,'Service PDF generation failed. Retry or narrow the filters.')
    if len(data)>8*1024*1024:raise HTTPException(413,'PDF is too large; narrow the date range')
    return data

def export_rows(actor,employee,start,end,status,branch,q):
    with database() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');conn.execute("SET LOCAL statement_timeout='8s'")
        user=live(conn,actor,admin=True);condition,args=where(user,employee,start,end,status,branch,q)
        rows=conn.execute(f'SELECT {PUBLIC} FROM simple_service_reports r WHERE {condition} ORDER BY r.employee_id,r.submitted_at,r.id LIMIT 251',args).fetchall();stamp,today,_=clock(conn)
        if len(rows)>250:raise HTTPException(413,'Export limit is 250 reports; narrow the filters')
        if not rows:raise HTTPException(404,'No authorized service reports match these filters')
        return rows,stamp,today

def export_event(actor,rows,kind):
    with database() as conn:
        user=live(conn,actor)
        # Recheck every included row before emitting a generated artifact.
        for row in rows:authorized_report(conn,row['id'],user)
        event(conn,user,kind,{'reports':len(rows)},rows[0]['id'] if len(rows)==1 else None,user['branch_id'] if user['role']=='LOCATION_ADMIN' else None)

@router.get('/export.zip')
def bulk(start:date|None=None,end:date|None=None,status:Status|None=None,branch_id:UUID|None=None,employee_id:UUID|None=None,q:str=Query('',max_length=150),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    rows,stamp,today=export_rows(actor,employee_id,start,end,status,branch_id,q);groups={}
    for row in rows:groups.setdefault(row['employee_id'],[]).append(row)
    if len(groups)>25:raise HTTPException(413,'Export limit is 25 employees; narrow the filters')
    out=io.BytesIO();total=0;names=set();manifest=[]
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as archive:
        for id,reports in groups.items():
            # Each group consists exclusively of the scoped snapshot query above.
            data=pdf_bytes(reports,stamp,start,end,label=f'Status filter: {status or "All"}; search: {q or "None"}');total+=len(data)
            if total>16*1024*1024:raise HTTPException(413,'Export is too large; narrow the filters')
            name=filename(reports[-1],today)
            if name in names:name=str(id)+'_'+name
            names.add(name);archive.writestr(name,data);manifest.append({'employee_id':str(id),'file':name,'reports':len(reports)})
        archive.writestr('manifest.json',json.dumps({'category':'Employee Service Summary','generated_at':stamp.isoformat(),'employees':manifest},indent=2))
    data=out.getvalue();export_event(actor,rows,'BULK_ZIP_DOWNLOADED');return Response(data,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="ServiceReports_{today:%Y%m%d}.zip"'})

@router.get('/employees/{employee_id}/pdf')
def summary_pdf(employee_id:UUID,start:date|None=None,end:date|None=None,status:Status|None=None,branch_id:UUID|None=None,q:str=Query('',max_length=150),actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    rows,stamp,today=export_rows(actor,employee_id,start,end,status,branch_id,q);data=pdf_bytes(rows,stamp,start,end,label=f'Status filter: {status or "All"}; search: {q or "None"}');export_event(actor,rows,'EMPLOYEE_PDF_DOWNLOADED');return Response(data,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{filename(rows[-1],today)}"'})

@router.get('/audit')
def history(offset:int=Query(0,ge=0),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,admin=True);condition='TRUE' if user['role']=='MANAGER' else 'branch_id=%s';args=() if user['role']=='MANAGER' else (user['branch_id'],)
        return conn.execute(f'SELECT * FROM simple_service_report_events WHERE {condition} ORDER BY created_at DESC,id LIMIT 100 OFFSET %s',(*args,offset)).fetchall()

def safe(value):return re.sub(r'[^A-Za-z0-9]+','_',str(value or '')).strip('_')[:60]

@router.post('/{id}/signed-copy',status_code=201)
async def upload_signed(id:UUID,request:Request,actor=Depends(current_employee)):
    """The engineer uploads the customer-signed paper report (photo or PDF, max 5 MB).
    Saved as <EmployeeID>_<Name>_<Reference>_signed.<ext>."""
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Only the engineer who wrote the report can upload its signed copy')
    from .joining import clean_upload
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>10485760:raise HTTPException(413,'File must be at most 10 MB')
    data,mime=clean_upload(data,request.headers.get('content-type',''),True,2400)
    if len(data)>5242880:raise HTTPException(413,'File must be at most 5 MB after processing')
    with database() as conn:
        user=live(conn,actor);row=authorized_report(conn,id,user)
        if row['employee_id']!=user['id']:raise HTTPException(403,'Own service reports only')
        n=conn.execute('SELECT count(*) AS n FROM simple_service_report_scans WHERE report_id=%s',(id,)).fetchone()['n']
        if n>=10:raise HTTPException(409,'This report already has 10 signed copies')
        name=f"{safe(row['employee_code'] or 'NOID')}_{safe(row['employee_name'])}_{safe(row['reference'])}_signed{'' if n==0 else '_'+str(n+1)}.{'pdf' if mime=='application/pdf' else 'jpg'}"
        scan=conn.execute('INSERT INTO simple_service_report_scans(report_id,employee_id,file_name,mime,content,sha256) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id,file_name,mime,uploaded_at',
            (id,user['id'],name,mime,data,hashlib.sha256(data).hexdigest())).fetchone()
        event(conn,user,'SIGNED_COPY_UPLOADED',{'file_name':name},id,row['branch_id']);audit(conn,user['id'],'SERVICE_REPORT_SIGNED_COPY',id)
        return scan

@router.get('/{id}/signed-copies')
def signed_list(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        authorized_report(conn,id,live(conn,actor))
        return conn.execute('SELECT id,file_name,mime,octet_length(content) AS size,uploaded_at FROM simple_service_report_scans WHERE report_id=%s ORDER BY uploaded_at',(id,)).fetchall()

@router.get('/{id}/signed-copies/{scan_id}')
def signed_file(id:UUID,scan_id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        authorized_report(conn,id,live(conn,actor))
        scan=conn.execute('SELECT file_name,mime,content FROM simple_service_report_scans WHERE id=%s AND report_id=%s',(scan_id,id)).fetchone()
        if not scan:raise HTTPException(404,'Signed copy unavailable')
        return Response(bytes(scan['content']),media_type=scan['mime'],headers={'Content-Disposition':f'attachment; filename="{scan["file_name"]}"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

@router.get('/{id}/pdf')
def individual_pdf(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        row=authorized_report(conn,id,live(conn,actor));stamp,_,_=clock(conn)
    data=pdf_bytes([row],stamp,single=True);export_event(actor,[row],'INDIVIDUAL_PDF_DOWNLOADED');return Response(data,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{row["reference"]}.pdf"'})

@router.get('/{id}')
def detail(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        row=authorized_report(conn,id,live(conn,actor));events=conn.execute('SELECT * FROM simple_service_report_events WHERE report_id=%s ORDER BY created_at,id',(id,)).fetchall();return {'report':row,'history':events}
