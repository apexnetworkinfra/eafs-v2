"""Phase 4: one call, independent assignments, append-only work and private photos."""
import hashlib
import io
import json
import os
import warnings
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool
from .db import database
from .authorization import clause,employee_scope,is_admin,call_branch_sql,require_branch
from .security import current_employee, unauthorized, audit

router=APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
OPEN=("OPEN","ON_HOLD","REWORK")
MAX_PHOTO=10485760

def fail(status,message): raise HTTPException(status,message)

class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)

class Team(Input):
    lead_engineer: UUID
    supporting_engineers: list[UUID]=Field(default_factory=list,max_length=20)

    @model_validator(mode="after")
    def distinct(self):
        members=[self.lead_engineer,*self.supporting_engineers]
        if len(set(members))!=len(members): raise ValueError("Each engineer may appear only once")
        return self

class CreateCall(Team):
    hospital_site: str=Field(min_length=1,max_length=200)
    customer_name: str=Field(min_length=1,max_length=200)
    customer_email: str=Field(min_length=3,max_length=254)
    issue: str=Field(min_length=1,max_length=8000)
    priority: Literal["LOW","NORMAL","HIGH","URGENT"]
    assignment_date: date
    photos_required: bool=Field(strict=True)
    due_date: date | None=None

    @model_validator(mode='after')
    def deadline(self):
        if self.due_date and self.due_date<self.assignment_date:raise ValueError('Due date cannot precede assignment date')
        return self

    @field_validator("customer_email")
    @classmethod
    def email(cls,value):
        # Match the existing identity policy without introducing another runtime dependency.
        import re
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",value): raise ValueError("Enter a valid customer email")
        return value.lower()

class Reassign(Team):
    reason: str=Field(min_length=1,max_length=4000)

class Work(Input):
    work_performed: str=Field(min_length=1,max_length=8000)
    findings: str=Field(min_length=1,max_length=8000)
    remarks: str=Field(default="",max_length=4000)
    on_hold: bool=Field(default=False,strict=True)
    pending_issues: str=Field(default="",max_length=4000)
    on_hold_reason: str=Field(default="",max_length=4000)
    photo_ids: list[UUID]=Field(default_factory=list,max_length=10)

    @model_validator(mode="after")
    def valid_work(self):
        if self.on_hold and (not self.pending_issues or not self.on_hold_reason):
            raise ValueError("On Hold requires work performed, pending issue and reason")
        if not self.on_hold and self.on_hold_reason: raise ValueError("Select On Hold to provide a hold reason")
        if len(set(self.photo_ids))!=len(self.photo_ids): raise ValueError("Duplicate photo")
        return self

def live(conn,actor,write=False,admin=False):
    if write:
        # Serialize task mutations, then lock the actor before session revalidation.
        # This deliberately favors correctness over parallel writes for this initial deployment.
        conn.execute("SELECT pg_advisory_xact_lock(4312044)")
        conn.execute("SELECT id FROM employees WHERE id=%s FOR UPDATE",(actor["id"],))
    row=conn.execute("""SELECT e.id,e.name,e.role,e.branch_id FROM employees e JOIN auth_sessions s ON s.employee_id=e.id
      WHERE e.id=%s AND e.active AND s.id=%s AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()""",
      (actor["id"],actor["session_id"])).fetchone()
    if not row: raise unauthorized()
    if row["role"]=="LOCATION_ADMIN" and not conn.execute("SELECT 1 FROM branches WHERE id=%s AND active",(row["branch_id"],)).fetchone():raise unauthorized()
    if admin and not is_admin(row): fail(403,"HR & Task Admin permission required")
    return row

def visible(conn,actor,call_id,lock=False):
    row=conn.execute(f"SELECT c.*,{call_branch_sql()} AS effective_branch_id FROM service_calls c WHERE c.id=%s"+(" FOR UPDATE OF c" if lock else ""),(call_id,)).fetchone()
    if row and actor["role"]=="LOCATION_ADMIN" and row["effective_branch_id"]!=actor.get("branch_id"):fail(404,"Service call not found")
    if not row or (not is_admin(actor) and not conn.execute(
        "SELECT 1 FROM assignments WHERE call_id=%s AND engineer_id=%s",(call_id,actor["id"])).fetchone()):
        fail(404,"Service call not found")
    return row

def active_assignment(conn,actor,call,accepted=True):
    if actor["role"]!="EMPLOYEE": fail(403,"Only an assigned employee may record service work")
    if call["status"] not in OPEN: fail(409,"Service call is not open for work")
    row=conn.execute("SELECT * FROM assignments WHERE call_id=%s AND engineer_id=%s AND ended_at IS NULL",
        (call["id"],actor["id"])).fetchone()
    if not row: fail(403,"Your assignment has ended; history remains available")
    if accepted and not row["accepted_at"]: fail(409,"Accept your own assignment before recording work")
    return row

def command(conn,actor,key,payload):
    fingerprint=hashlib.sha256(json.dumps(jsonable_encoder(payload),sort_keys=True,separators=(",",":")).encode()).hexdigest()
    old=conn.execute("SELECT request_hash,response FROM task_commands WHERE actor_id=%s AND operation_key=%s",
        (actor["id"],key)).fetchone()
    if old and old["request_hash"]!=fingerprint: fail(409,"This operation key was used for a different request")
    return fingerprint,old["response"] if old else None

def remember(conn,actor,key,fingerprint,result):
    encoded=jsonable_encoder(result)
    conn.execute("INSERT INTO task_commands(actor_id,operation_key,request_hash,response) VALUES(%s,%s,%s,%s)",
        (actor["id"],key,fingerprint,Jsonb(encoded)))
    return encoded

def event(conn,actor,call_id,kind,details):
    conn.execute("INSERT INTO task_events(call_id,actor_id,kind,details) VALUES(%s,%s,%s,%s)",
        (call_id,actor["id"],kind,Jsonb(jsonable_encoder(details))))
    audit(conn,actor["id"],"TASK_"+kind,call_id)

def add_team(conn,call_id,body):
    team=[(body.lead_engineer,"LEAD"),*((engineer,"SUPPORT") for engineer in body.supporting_engineers)]
    members=conn.execute("SELECT id,name,role,active,branch_id FROM employees WHERE id=ANY(%s) ORDER BY id FOR SHARE",
        ([item[0] for item in team],)).fetchall()
    if len(members)!=len(team) or any(m["role"]!="EMPLOYEE" or not m["active"] for m in members):
        fail(422,"Assign active Attendance & Task Employees only")
    branch=members[0]['branch_id'] if members else None
    if branch is None or any(m['branch_id']!=branch for m in members):fail(422,'All assigned engineers must belong to one active branch')
    require_branch(conn,branch)
    declared=conn.execute(f'SELECT {call_branch_sql()} AS branch_id FROM service_calls c WHERE c.id=%s',(call_id,)).fetchone()['branch_id']
    if declared is not None and declared!=branch:fail(422,'Engineers must belong to the service branch')
    result=[]
    for engineer,role in team:
        result.append(conn.execute("""INSERT INTO assignments(call_id,engineer_id,responsibility,assigned_at)
          VALUES(%s,%s,%s,clock_timestamp()) RETURNING *""",(call_id,engineer,role)).fetchone())
    return result

@router.get("/engineers")
def engineers(q: str=Query(default="",max_length=150),offset: int=Query(default=0,ge=0),
              limit: int=Query(default=50,ge=1,le=100),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,admin=True)
        scoped,args=clause(user,"branch_id")
        term="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
        return conn.execute(f"""SELECT id,name,email FROM employees WHERE ({scoped}) AND active AND role='EMPLOYEE'
          AND (name ILIKE %s OR email ILIKE %s) ORDER BY lower(name),id LIMIT %s OFFSET %s""",(*args,term,term,limit,offset)).fetchall()

@router.get("")
def bucket(q: str=Query(default="",max_length=150),state: Literal["ALL","OPEN","ON_HOLD","REWORK","CLOSED","PENDING_APPROVAL"]="ALL",
           offset: int=Query(default=0,ge=0),limit: int=Query(default=50,ge=1,le=100),
           employee_id: UUID|None=None,start: date|None=None,end: date|None=None,actor=Depends(current_employee)):
    from .employee_services import validate_range,participation
    validate_range(start,end)
    with database() as conn:
        user=live(conn,actor,admin=employee_id is not None)
        term="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
        if employee_id:employee_scope(conn,user,employee_id)
        scoped,args=clause(user,call_branch_sql())
        if user['role']=='EMPLOYEE':
            scoped='EXISTS(SELECT 1 FROM assignments own WHERE own.call_id=c.id AND own.engineer_id=%s)';args=(user['id'],)
        rows=conn.execute(f"""SELECT c.* FROM service_calls c
          WHERE ({scoped}) AND (%s IN ('MANAGER','LOCATION_ADMIN') OR EXISTS(SELECT 1 FROM assignments a WHERE a.call_id=c.id AND a.engineer_id=%s))
          AND (%s='ALL' OR c.status=%s) AND (c.call_number ILIKE %s OR c.hospital_site ILIKE %s)
          AND (%s::uuid IS NULL OR EXISTS(SELECT 1 FROM assignments ea WHERE ea.call_id=c.id AND ea.engineer_id=%s))
          AND (%s::date IS NULL OR c.assignment_date>=%s) AND (%s::date IS NULL OR c.assignment_date<=%s)
          ORDER BY c.created_at DESC,c.id DESC LIMIT %s OFFSET %s""",(*args,user["role"],user["id"],state,state,term,term,employee_id,employee_id,start,start,end,end,limit,offset)).fetchall()
        if employee_id:
            history=participation(conn,employee_id,[r['id'] for r in rows])
            for row in rows:row['employee_participation']=history.get(row['id'],[])
        return rows

@router.post("",status_code=201)
def create(body: CreateCall,key: UUID=Header(alias="Idempotency-Key"),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True,admin=True)
        payload=body.model_dump()
        if 'due_date' not in body.model_fields_set:payload.pop('due_date') # Keep older pending command fingerprints compatible.
        fingerprint,old=command(conn,user,key,{"operation":"CREATE","body":payload})
        if old: return old
        lead=employee_scope(conn,user,body.lead_engineer)
        branch=require_branch(conn,lead['branch_id'])
        call=conn.execute("""INSERT INTO service_calls(branch_id,original_assigner_id,hospital_site,customer_name,customer_email,issue,
          priority,assignment_date,photos_required,due_date,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp()) RETURNING *""",
          (branch,user["id"],body.hospital_site,body.customer_name,body.customer_email,body.issue,body.priority,body.assignment_date,body.photos_required,body.due_date)).fetchone()
        team=add_team(conn,call["id"],body)
        event(conn,user,call["id"],"CREATED",{"assignments":team})
        return remember(conn,user,key,fingerprint,call)

@router.get("/{call_id}")
def detail(call_id: UUID,actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor);call=visible(conn,user,call_id)
        call["assignments"]=conn.execute("""SELECT a.*,e.name,e.email FROM assignments a JOIN employees e ON e.id=a.engineer_id
          WHERE call_id=%s ORDER BY assigned_at,id""",(call_id,)).fetchall()
        work=conn.execute("""SELECT w.*,a.engineer_id,a.responsibility,coalesce(w.engineer_name,e.name) AS author_name
          FROM work_updates w JOIN assignments a ON a.id=w.assignment_id JOIN employees e ON e.id=a.engineer_id
          WHERE a.call_id=%s ORDER BY w.created_at,w.id""",(call_id,)).fetchall()
        for row in work:
            row["photos"]=conn.execute("SELECT id,mime_type,byte_size,created_at FROM media WHERE work_update_id=%s ORDER BY created_at,id",(row["id"],)).fetchall()
        call["work_updates"]=work
        call["history"]=conn.execute("SELECT id,actor_id,kind,details,created_at FROM task_events WHERE call_id=%s ORDER BY created_at,id",(call_id,)).fetchall()
        return call

@router.post("/{call_id}/accept")
def accept(call_id: UUID,key: UUID=Header(alias="Idempotency-Key"),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True);call=visible(conn,user,call_id,True)
        fingerprint,old=command(conn,user,key,{"operation":"ACCEPT","call_id":call_id})
        if old: return old
        assignment=active_assignment(conn,user,call,False)
        if not assignment["accepted_at"]:
            assignment=conn.execute("UPDATE assignments SET accepted_at=clock_timestamp() WHERE id=%s RETURNING *",(assignment["id"],)).fetchone()
            event(conn,user,call_id,"ACCEPTED",{"assignment_id":assignment["id"],"engineer_name":user["name"]})
        return remember(conn,user,key,fingerprint,assignment)

@router.post("/{call_id}/reassign")
def reassign(call_id: UUID,body: Reassign,key: UUID=Header(alias="Idempotency-Key"),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True,admin=True);call=visible(conn,user,call_id,True)
        fingerprint,old=command(conn,user,key,{"operation":"REASSIGN","call_id":call_id,"body":body.model_dump()})
        if old: return old
        if call["status"] not in OPEN: fail(409,"Only unfinished service calls can be reassigned")
        previous=conn.execute("UPDATE assignments SET ended_at=clock_timestamp() WHERE call_id=%s AND ended_at IS NULL RETURNING *",(call_id,)).fetchall()
        team=add_team(conn,call_id,body)
        conn.execute("UPDATE service_calls SET status='OPEN' WHERE id=%s",(call_id,))
        event(conn,user,call_id,"REASSIGNED",{"reason":body.reason,"previous":previous,"assignments":team})
        return remember(conn,user,key,fingerprint,{"id":call_id,"call_number":call["call_number"],"status":"OPEN","assignments":team})

@router.post("/{call_id}/work",status_code=201)
def work(call_id: UUID,body: Work,key: UUID=Header(alias="Idempotency-Key"),actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor,write=True);call=visible(conn,user,call_id,True)
        fingerprint,old=command(conn,user,key,{"operation":"WORK","call_id":call_id,"body":body.model_dump()})
        if old: return old
        assignment=active_assignment(conn,user,call)
        if call["photos_required"] and not body.photo_ids: fail(422,"At least one service photo is required for each work update")
        uploads=[]
        for photo_id in body.photo_ids:
            upload=conn.execute("""SELECT u.* FROM task_photo_uploads u WHERE u.id=%s AND u.assignment_id=%s
              AND u.uploader_id=%s AND u.expires_at>clock_timestamp() AND NOT EXISTS(SELECT 1 FROM media WHERE task_upload_id=u.id)""",
              (photo_id,assignment["id"],user["id"])).fetchone()
            if not upload: fail(422,"A photo is unavailable, already used, expired, or belongs to another assignment. Capture again.")
            uploads.append(upload)
        row=conn.execute("""INSERT INTO work_updates(assignment_id,work_performed,findings,remarks,pending_issues,on_hold_reason)
          VALUES(%s,%s,%s,%s,%s,%s) RETURNING *""",(assignment["id"],body.work_performed,body.findings,body.remarks,
          body.pending_issues or None,body.on_hold_reason if body.on_hold else None)).fetchone()
        for upload in uploads:
            conn.execute("""INSERT INTO media(uploader_id,work_update_id,storage_key,mime_type,byte_size,task_upload_id)
              VALUES(%s,%s,%s,'image/jpeg',%s,%s)""",(user["id"],row["id"],upload["storage_key"],upload["byte_size"],upload["id"]))
        status="ON_HOLD" if body.on_hold else "OPEN"
        conn.execute("UPDATE service_calls SET status=%s WHERE id=%s",(status,call_id))
        event(conn,user,call_id,"ON_HOLD" if body.on_hold else "WORK_ADDED",{"work_update_id":row["id"],"previous_status":call["status"],"status":status})
        return remember(conn,user,key,fingerprint,{**row,"status":status})

def root():
    return Path(os.environ.get("ATTENDANCE_MEDIA_ROOT","./private-media")).resolve()/"service-photos"

def store_photo(call_id,raw,mime,actor):
    # Verify authorization before decoding and again under the mutation lock before writing.
    with database() as conn:
        user=live(conn,actor,write=True);call=visible(conn,user,call_id,True);assignment=active_assignment(conn,user,call)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error",Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as source:
                    if source.format not in ("JPEG","PNG") or (source.format=="JPEG")!=(mime=="image/jpeg"):
                        fail(422,"Photo content does not match its image type")
                    source.load()
                    image=ImageOps.exif_transpose(source).convert("RGB");image.thumbnail((1600,1600))
                    output=io.BytesIO();image.save(output,format="JPEG",quality=88);normalized=output.getvalue()
        except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
            fail(422,"Use a valid JPEG or PNG service photo")
        folder=root();folder.mkdir(parents=True,exist_ok=True)
        storage_key=uuid4().hex+".jpg";path=folder/storage_key
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as stream: stream.write(normalized)
            row=conn.execute("""INSERT INTO task_photo_uploads(assignment_id,uploader_id,storage_key,byte_size)
              VALUES(%s,%s,%s,%s) RETURNING id,expires_at""",(assignment["id"],user["id"],storage_key,len(normalized))).fetchone()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return row

@router.post("/{call_id}/photos",status_code=201)
async def upload(call_id: UUID,request: Request,actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor);active_assignment(conn,user,visible(conn,user,call_id))
    mime=request.headers.get("content-type","").split(";")[0].strip().lower()
    if mime not in ("image/jpeg","image/png"): fail(415,"Upload a JPEG or PNG photo")
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>MAX_PHOTO: fail(413,"Service photos must be no larger than 10 MiB")
    if not raw: fail(422,"A service photo is required")
    return await run_in_threadpool(store_photo,call_id,bytes(raw),mime,actor)

@router.get("/{call_id}/photos/{photo_id}")
def photo(call_id: UUID,photo_id: UUID,actor=Depends(current_employee)):
    with database() as conn:
        user=live(conn,actor);visible(conn,user,call_id)
        row=conn.execute("""SELECT m.storage_key,m.mime_type,m.task_upload_id FROM media m JOIN work_updates w ON w.id=m.work_update_id
          JOIN assignments a ON a.id=w.assignment_id WHERE m.id=%s AND a.call_id=%s""",(photo_id,call_id)).fetchone()
        if not row: fail(404,"Service photo not found")
        # Pre-existing relative media keys remain readable from the retained media root.
        base=root() if row["task_upload_id"] else root().parent
        path=(base/row["storage_key"]).resolve()
        if not path.is_relative_to(base) or not path.is_file(): fail(404,"Service photo unavailable")
        return FileResponse(path,media_type=row["mime_type"],headers={"Cache-Control":"no-store"})
