"""Immutable consolidated lead reports and original-assigner decisions."""
from typing import Literal
from uuid import UUID
from fastapi import APIRouter,Depends,Header,Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from pydantic import Field,model_validator
from psycopg.types.json import Jsonb
from .db import database
from .authorization import clause,call_branch_sql
from .security import current_employee
from .tasks import Input,live,visible,active_assignment,command,remember,event,fail

router=APIRouter(prefix='/api/v1/tasks',tags=['reports'])

class FinalReport(Input):
    work_performed: str=Field(min_length=1,max_length=8000)
    findings: str=Field(min_length=1,max_length=8000)
    resolution_status: Literal['COMPLETED']
    resolution: str=Field(min_length=1,max_length=8000)
    remarks: str=Field(default='',max_length=4000)

class Decision(Input):
    decision: Literal['APPROVED','REJECTED']
    remarks: str=Field(default='',max_length=4000)
    @model_validator(mode='after')
    def rejection(self):
        if self.decision=='REJECTED' and not self.remarks: raise ValueError('Rejection remarks required')
        return self

@router.get('/pending-approvals')
def pending(offset: int=Query(default=0,ge=0),limit: int=Query(default=50,ge=1,le=100),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,admin=True)
        scoped,args=clause(user,call_branch_sql())
        return conn.execute(f'''SELECT c.id,c.call_number,c.hospital_site,r.id AS report_id,r.version,r.submitted_at
          FROM service_calls c JOIN service_reports r ON r.call_id=c.id
          WHERE ({scoped}) AND c.original_assigner_id=%s AND c.status='PENDING_APPROVAL'
          AND NOT EXISTS(SELECT 1 FROM report_reviews WHERE report_id=r.id)
          ORDER BY r.submitted_at,c.id LIMIT %s OFFSET %s''',(*args,user['id'],limit,offset)).fetchall()

@router.post('/{call_id}/reports',status_code=201)
def submit(call_id: UUID,body: FinalReport,key: UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True);call=visible(conn,user,call_id,True)
        fingerprint,old=command(conn,user,key,{'operation':'REPORT','call_id':call_id,'body':body.model_dump()})
        if old:return old
        assignment=active_assignment(conn,user,call)
        if assignment['responsibility']!='LEAD':fail(403,'Only the current accepted lead may submit the final report')
        history=conn.execute('''SELECT w.id,w.work_performed,w.findings,w.remarks,w.pending_issues,w.on_hold_reason,
          w.created_at,a.engineer_id,a.responsibility,coalesce(w.engineer_name,e.name) AS engineer_name
          FROM work_updates w JOIN assignments a ON a.id=w.assignment_id JOIN employees e ON e.id=a.engineer_id
          WHERE a.call_id=%s ORDER BY w.created_at,w.id''',(call_id,)).fetchall()
        photos=conn.execute('''SELECT m.id,m.work_update_id,m.mime_type,m.created_at FROM media m JOIN work_updates w ON w.id=m.work_update_id
          JOIN assignments a ON a.id=w.assignment_id WHERE a.call_id=%s ORDER BY m.created_at,m.id''',(call_id,)).fetchall()
        if call['photos_required'] and not photos:fail(422,'Add at least one service photo to a work update before submitting this final report')
        team=conn.execute('''SELECT a.id,a.engineer_id,a.responsibility,a.assigned_at,a.accepted_at,a.ended_at,e.name
          FROM assignments a JOIN employees e ON e.id=a.engineer_id WHERE a.call_id=%s ORDER BY a.assigned_at,a.id''',(call_id,)).fetchall()
        snapshot={**body.model_dump(),'call':call,'lead':{'id':user['id'],'name':user['name']},'engineers':team,'work_history':history,'photos':photos}
        version=conn.execute('SELECT coalesce(max(version),0)+1 AS v FROM service_reports WHERE call_id=%s',(call_id,)).fetchone()['v']
        row=conn.execute('''INSERT INTO service_reports(call_id,lead_assignment_id,version,content)
          VALUES(%s,%s,%s,%s) RETURNING id,call_id,version,submitted_at''',(call_id,assignment['id'],version,Jsonb(jsonable_encoder(snapshot)))).fetchone()
        event(conn,user,call_id,'REPORT_SUBMITTED',row)
        return remember(conn,user,key,fingerprint,row)

@router.get('/{call_id}/reports')
def history(call_id: UUID,actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor);visible(conn,user,call_id)
        rows=conn.execute('''SELECT r.id,r.version,r.submitted_at,r.content,v.id AS review_id,v.decision,v.remarks AS review_remarks,
          v.reviewer_id,v.reviewer_name,v.reviewed_at,p.id AS pdf_id,p.sha256 AS pdf_sha256,p.byte_size AS pdf_bytes,
          j.id AS delivery_id,j.status AS delivery_status,j.adapter,j.attempts,j.next_attempt_at,j.last_error,j.sent_at,j.provider_message_id
          FROM service_reports r LEFT JOIN report_reviews v ON v.report_id=r.id
          LEFT JOIN report_pdfs p ON p.report_id=r.id LEFT JOIN delivery_jobs j ON j.review_id=v.id
          WHERE r.call_id=%s ORDER BY r.version DESC''',(call_id,)).fetchall()
        for row in rows:
            row['delivery_events']=conn.execute('''SELECT attempt,kind,details,created_at FROM delivery_attempt_events
              WHERE job_id=%s ORDER BY id''',(row['delivery_id'],)).fetchall() if row['delivery_id'] else []
        return rows

@router.post('/{call_id}/reports/{report_id}/review')
def review(call_id: UUID,report_id: UUID,body: Decision,key: UUID=Header(alias='Idempotency-Key'),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True,admin=True);call=visible(conn,user,call_id,True)
        if call['original_assigner_id']!=user['id']:fail(403,'Only the original task assigner may approve or reject')
        fingerprint,old=command(conn,user,key,{'operation':'REVIEW','call_id':call_id,'report_id':report_id,'body':body.model_dump()})
        if old:return old
        report=conn.execute('SELECT id,workflow_version,version FROM service_reports WHERE id=%s AND call_id=%s',(report_id,call_id)).fetchone()
        if not report:fail(404,'Report not found')
        latest=conn.execute('SELECT max(version) AS v FROM service_reports WHERE call_id=%s',(call_id,)).fetchone()['v']
        if report['workflow_version']!=1 or report['version']!=latest or call['status']!='PENDING_APPROVAL' or conn.execute('SELECT 1 FROM report_reviews WHERE report_id=%s',(report_id,)).fetchone():
            fail(409,'This report is no longer pending approval')
        row=conn.execute('''INSERT INTO report_reviews(report_id,reviewer_id,decision,remarks) VALUES(%s,%s,%s,%s)
          RETURNING id,report_id,reviewer_id,reviewer_name,decision,remarks,reviewed_at''',(report_id,user['id'],body.decision,body.remarks)).fetchone()
        event(conn,user,call_id,'REPORT_'+body.decision,row)
        return remember(conn,user,key,fingerprint,row)

@router.get('/{call_id}/reports/{report_id}/pdf')
def pdf(call_id: UUID,report_id: UUID,actor=Depends(current_employee)):
    from .delivery import private_path
    with database() as conn:
        user=live(conn,actor);visible(conn,user,call_id)
        row=conn.execute('''SELECT p.storage_key,c.call_number FROM report_pdfs p JOIN service_reports r ON r.id=p.report_id
          JOIN service_calls c ON c.id=r.call_id JOIN report_reviews v ON v.report_id=r.id
          WHERE r.id=%s AND r.call_id=%s AND v.decision='APPROVED' ''',(report_id,call_id)).fetchone()
        if not row:fail(404,'Approved PDF is not available yet')
        path=private_path(row['storage_key'])
        if not path.is_file():fail(404,'Approved PDF unavailable')
        return FileResponse(path,media_type='application/pdf',filename=f"{row['call_number']}-service-report.pdf",headers={'Cache-Control':'no-store'})
