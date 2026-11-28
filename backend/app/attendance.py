"""Attendance mutations are serialized per employee; timestamps come from PostgreSQL."""
import hashlib
import io
import json
import os
import warnings
from datetime import timedelta, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from .db import database
from .correction_policy import overlay,latest,unpaid_period
from .attendance_policy import enrich,timezone_for,server_clock,assigned_shift,attendance_shift_day
from zoneinfo import ZoneInfo
from .authorization import clause,employee_scope,is_admin,call_branch_sql,require_branch
from .security import current_employee, audit, unauthorized

router = APIRouter(prefix="/api/v1/attendance", tags=["attendance"])
MAX_IMAGE_BYTES = 10 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000
COUNT_KEYS = ("scanning", "record_shifting", "refilling", "merging", "supporting_work", "quality_check", "bookmark")
Count = Annotated[StrictInt, Field(ge=0, le=2147483647)]

def fail(status, code, message):
    raise HTTPException(status, {"code": code, "message": message})

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Location(Input):
    latitude: float = Field(ge=-90, le=90, strict=True)
    longitude: float = Field(ge=-180, le=180, strict=True)
    accuracy_m: float = Field(ge=0, le=20000000, strict=True)
    age_ms: Annotated[StrictInt, Field(ge=0, le=30000)]
    precision: Literal["PRECISE", "APPROXIMATE"]

OFFLINE_MAX_AGE=timedelta(days=7)      # older offline punches are refused
OFFLINE_REVIEW_AFTER=timedelta(hours=24)  # held longer than this: flagged for admin review

class PunchIn(Input):
    selfie_upload_id: UUID
    captured_at: datetime|None = None   # set only when the phone saved the punch offline
    location: Location|None = None   # optional only for employees whose location rule is OFF
    place: str|None = Field(default=None, max_length=200)

class PunchOut(Input):
    captured_at: datetime|None = None
    location: Location|None = None
    place: str|None = Field(default=None, max_length=200)

def location_rule(conn, employee_id):
    row=conn.execute("SELECT location_rule FROM employees WHERE id=%s",(employee_id,)).fetchone()
    return (row or {}).get("location_rule") or "OFFICE"

def punch_time(conn, captured_at):
    """Server time for live punches; the phone's capture time for offline punches (bounded)."""
    now=server_clock(conn)
    if captured_at is None:return now,False
    if captured_at.tzinfo is None:fail(422,"CAPTURED_AT_TIMEZONE","Offline punch time must include a timezone")
    if captured_at>now+timedelta(minutes=2):fail(422,"CAPTURED_AT_FUTURE","Phone time is ahead of the server. Correct the phone's date and time.")
    if now-captured_at>OFFLINE_MAX_AGE:fail(422,"OFFLINE_TOO_OLD","This offline punch is older than 7 days. Ask HR for a correction.")
    return captured_at,True

def save_offline(conn, attendance_id, kind, captured_at):
    conn.execute("INSERT INTO attendance_offline(attendance_id,kind,captured_at) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(attendance_id,kind,captured_at))

def save_place(conn, attendance_id, kind, place):
    place=(place or "").strip()
    if place:
        conn.execute("INSERT INTO attendance_places(attendance_id,kind,place) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(attendance_id,kind,place[:200]))

class Duty(Input):
    hospital_branch: str = Field(min_length=1, max_length=200)
    assigned_work: str = Field(min_length=1, max_length=4000)
    activity_counts: dict[str, Count]
    other_counts: dict[str, Count] = Field(default_factory=dict, max_length=20)
    ip_files: Count
    ip_pages: Count
    op_files: Count
    op_pages: Count
    remarks: str = Field(default="", max_length=4000)

    @field_validator("hospital_branch", "assigned_work")
    @classmethod
    def nonblank(cls, value):
        if not value.strip(): raise ValueError("Required field")
        return value.strip()

    @field_validator("activity_counts")
    @classmethod
    def activities(cls, value):
        if set(value) != set(COUNT_KEYS): raise ValueError("Use exactly the seven named PDF activity fields")
        return value

    @field_validator("other_counts")
    @classmethod
    def other_labels(cls, value):
        if any(not key.strip() or key != key.strip() or len(key)>80 for key in value):
            raise ValueError("Other count labels must be 1-80 characters without surrounding whitespace")
        return value

def live(conn, actor, write=False):
    # Lock employee before checking the live session: identity changes cannot race writes.
    if write:
        conn.execute("SELECT id FROM employees WHERE id=%s FOR UPDATE", (actor["id"],))
    row = conn.execute("""SELECT e.id,e.name,e.role,e.branch_id FROM employees e JOIN auth_sessions s ON s.employee_id=e.id
        WHERE e.id=%s AND e.active AND s.id=%s AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()""",
        (actor["id"],actor["session_id"])).fetchone()
    if not row: raise unauthorized()
    if row["role"]=="LOCATION_ADMIN" and not conn.execute("SELECT 1 FROM branches WHERE id=%s AND active",(row["branch_id"],)).fetchone():raise unauthorized()
    if write and row["role"] != "EMPLOYEE": fail(403,"EMPLOYEE_REQUIRED","Only employees may submit their own attendance")
    return row

def receipt(conn, actor, operation, key, payload):
    fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",", ":"),default=str).encode()).hexdigest()
    old=conn.execute("SELECT request_hash,response,status FROM attendance_commands WHERE actor_id=%s AND operation=%s AND operation_key=%s",
        (actor["id"],operation,key)).fetchone()
    if old:
        if old["request_hash"] != fingerprint: fail(409,"KEY_CONFLICT","This operation key was used for a different request")
        if old["status"]==409: fail(409,"OPERATION_CANCELLED","This uncommitted attempt was cancelled. Capture and submit again.")
        return fingerprint, old["response"]
    return fingerprint, None

def record_command(conn, actor, operation, key, fingerprint, response, command_id, status=201):
    data=jsonable_encoder(response)
    conn.execute("""INSERT INTO attendance_commands(id,actor_id,operation,operation_key,request_hash,status,response)
        VALUES(%s,%s,%s,%s,%s,%s,%s)""", (command_id,actor["id"],operation,key,fingerprint,status,Jsonb(data)))
    return data

def view(conn, attendance_id, actor):
    row=conn.execute("""SELECT a.id,a.employee_id,e.name AS employee_name,a.punched_in_at,a.punched_out_at,
       a.in_lat,a.in_lon,a.out_lat,a.out_lon,a.in_location,a.out_location,a.capture_version,a.location_exempt,
       (SELECT p.place FROM attendance_places p WHERE p.attendance_id=a.id AND p.kind='IN') AS in_place,
       (SELECT p.place FROM attendance_places p WHERE p.attendance_id=a.id AND p.kind='OUT') AS out_place,
       EXISTS(SELECT 1 FROM attendance_offline o WHERE o.attendance_id=a.id) AS offline,
       EXISTS(SELECT 1 FROM attendance_offline o WHERE o.attendance_id=a.id AND o.received_at-o.captured_at>interval '24 hours') AS offline_review,a.branch_id,e.employee_code,b.name AS branch_name,a.shift_start_at,a.shift_end_at,a.shift_label,COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date) AS attendance_date,COALESCE(a.attendance_timezone,'Asia/Kolkata') AS timezone,
       r.id AS report_id FROM attendance a JOIN employees e ON e.id=a.employee_id LEFT JOIN branches b ON b.id=a.branch_id
       LEFT JOIN duty_reports r ON r.attendance_id=a.id WHERE a.id=%s""", (attendance_id,)).fetchone()
    if not row or (actor["role"]=="EMPLOYEE" and row["employee_id"]!=actor["id"]) or (row and actor["role"]=="LOCATION_ADMIN" and row["branch_id"]!=actor.get("branch_id")):
        fail(404,"NOT_FOUND","Attendance record is unavailable")
    row["state"] = "CLOSED" if row["punched_out_at"] else "OPEN"
    row["working_duration_seconds"] = max(0,int((row["punched_out_at"]-row["punched_in_at"]).total_seconds())) if row["punched_out_at"] else None
    return overlay(enrich(row),latest(conn,row["employee_id"],row["attendance_date"]))

def own_open(conn, attendance_id, actor):
    row=view(conn,attendance_id,actor)
    if row["employee_id"]!=actor["id"]: fail(404,"NOT_FOUND","Attendance record is unavailable")
    if row["state"]!="OPEN": fail(409,"ATTENDANCE_CLOSED","This attendance session is already closed")
    return row

def event(conn, actor, attendance_id, kind, stamp, command_id, location=None, report_id=None):
    conn.execute("""INSERT INTO attendance_events(attendance_id,actor_id,kind,occurred_at,command_id,location,report_id)
      VALUES(%s,%s,%s,%s,%s,%s,%s)""", (attendance_id,actor["id"],kind,stamp,command_id,Jsonb(location) if location else None,report_id))
    audit(conn,actor["id"],kind,attendance_id)

def media_root():
    return Path(os.environ.get("ATTENDANCE_MEDIA_ROOT","./private-media")).resolve()

def upload_bytes(data, mime, key, actor):
    if mime not in ("image/jpeg","image/png"): fail(415,"IMAGE_TYPE","Use a JPEG or PNG selfie")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in ("JPEG","PNG") or image.width*image.height>20_000_000:
                    fail(415,"IMAGE_TYPE","Unsupported or oversized decoded image")
                if mime != ("image/jpeg" if image.format=="JPEG" else "image/png"):
                    fail(415,"IMAGE_TYPE","Image content does not match its declared type")
                image.load()
                clean=ImageOps.exif_transpose(image).convert("RGB")
                clean.thumbnail((1600,1600))
                output=io.BytesIO();clean.save(output,format="JPEG",quality=85)
                normalized=output.getvalue()
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        fail(415,"INVALID_IMAGE","Invalid or unsafe image")
    path=None
    try:
        with database() as conn:
            live(conn,actor,write=True)
            fingerprint,old=receipt(conn,actor,"SELFIE_UPLOAD",key,{"mime":mime,"sha256":hashlib.sha256(data).hexdigest()})
            if old: return old
            relative=f"selfies/{uuid4().hex}.jpg";path=media_root()/relative
            path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as stream: stream.write(normalized)
            row=conn.execute("""INSERT INTO attendance_selfie_uploads(employee_id,storage_key,byte_size,sha256)
               VALUES(%s,%s,%s,%s) RETURNING id,expires_at""", (actor["id"],relative,len(normalized),hashlib.sha256(normalized).hexdigest())).fetchone()
            response=record_command(conn,actor,"SELFIE_UPLOAD",key,fingerprint,{"upload_id":row["id"],"expires_at":row["expires_at"]},uuid4())
        return response
    except Exception:
        if path is not None: path.unlink(missing_ok=True)
        raise

@router.post("/selfies",status_code=201)
async def upload(request: Request, idempotency_key: UUID=Header(), actor=Depends(current_employee)):
    # Raw image stream avoids unbounded multipart spooling. File names are never accepted.
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>MAX_IMAGE_BYTES: fail(413,"IMAGE_TOO_LARGE","Selfie limit is 10 MiB")
        data.extend(chunk)
    if not data: fail(422,"SELFIE_REQUIRED","Capture a selfie first")
    return await run_in_threadpool(upload_bytes,bytes(data),request.headers.get("content-type",""),idempotency_key,actor)

@router.get("/me/current")
def current(actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor)
        if person["role"]!="EMPLOYEE": fail(403,"EMPLOYEE_REQUIRED","Employee attendance access required")
        row=conn.execute("SELECT id FROM attendance WHERE employee_id=%s AND punched_out_at IS NULL AND NOT administratively_closed",(actor["id"],)).fetchone()
        stamp=server_clock(conn);zone=timezone_for(conn,person['branch_id']);today=attendance_shift_day(conn,actor['id'],stamp,zone,person['branch_id'])
        recent=conn.execute("SELECT id FROM attendance WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%s ORDER BY punched_in_at DESC LIMIT 1",(actor['id'],today)).fetchone()
        manual=conn.execute('SELECT id,status,payable_duration_microseconds FROM attendance_manual WHERE employee_id=%s AND attendance_date=%s',(actor['id'],today)).fetchone()
        active=view(conn,row['id'],person) if row else None
        return {'state':active['state'] if active else 'COMPLETED' if recent or manual or latest(conn,actor['id'],today) else 'NOT_PUNCHED_IN','attendance':active,
          'today':view(conn,recent['id'],person) if recent else None,'manual':manual,'server_date':stamp.astimezone(ZoneInfo(zone)).date(),'attendance_day':today,'server_time':stamp,'timezone':zone,
          'day_off':__import__('app.scheduling_rules',fromlist=['ScheduleContext']).ScheduleContext(conn,today,today).off(actor['id'],person['branch_id'],today),'shift':assigned_shift(conn,actor['id'],today,person['branch_id']),'location_rule':location_rule(conn,actor['id']),'company_name':os.environ.get('COMPANY_NAME') or 'Grazetech Workforce',
          'correction':latest(conn,actor['id'],today),'synthetic_preview':os.environ.get('DASHBOARD_DATASET')=='synthetic_preview'}

class Resolve(Input):
    operation: Literal["PUNCH_IN","DUTY_REPORT","PUNCH_OUT"]
    key: UUID
    attendance_id: UUID | None = None
    body: dict

@router.post("/operations/resolve")
def resolve(body:Resolve,actor=Depends(current_employee)):
    """Resolve uncertainty without resending old GPS: commit receipt or a cancellation tombstone."""
    try:
        if body.operation=="PUNCH_IN": payload=PunchIn.model_validate(body.body).model_dump(mode="json")
        else:
            if body.attendance_id is None:fail(422,"ATTENDANCE_REQUIRED","Attendance ID required")
            parsed=(Duty if body.operation=="DUTY_REPORT" else PunchOut).model_validate(body.body)
            payload={"id":str(body.attendance_id),**parsed.model_dump()}
    except ValidationError:fail(422,"INVALID_RECEIPT","Invalid original request")
    with database() as conn:
        person=live(conn,actor,write=True)
        if body.attendance_id is not None:view(conn,body.attendance_id,person)
        fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",", ":"),default=str).encode()).hexdigest()
        old=conn.execute("SELECT request_hash,status,response FROM attendance_commands WHERE actor_id=%s AND operation=%s AND operation_key=%s",
            (actor["id"],body.operation,body.key)).fetchone()
        if old:
            if old["request_hash"]!=fingerprint:fail(409,"KEY_CONFLICT","Operation does not match the saved request")
            return {"committed":old["status"] in (200,201),"result":old["response"]}
        record_command(conn,actor,body.operation,body.key,fingerprint,{"code":"OPERATION_CANCELLED"},uuid4(),status=409)
        return {"committed":False,"result":None}

@router.post("/punch-in",status_code=201)
def punch_in(body: PunchIn,idempotency_key: UUID=Header(),actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor,write=True)
        fingerprint,old=receipt(conn,actor,"PUNCH_IN",idempotency_key,body.model_dump(mode="json"))
        if old:return old
        if conn.execute("SELECT id FROM attendance WHERE employee_id=%s AND punched_out_at IS NULL AND NOT administratively_closed",(actor["id"],)).fetchone():
            fail(409,"ACTIVE_ATTENDANCE_EXISTS","You have already punched in")
        stamp,offline=punch_time(conn,body.captured_at);zone=timezone_for(conn,person['branch_id']);day=attendance_shift_day(conn,actor['id'],stamp,zone,person['branch_id'])
        unpaid_period(conn,actor['id'],day)
        if conn.execute("SELECT 1 FROM attendance WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%s UNION ALL SELECT 1 FROM attendance_manual WHERE employee_id=%s AND attendance_date=%s",(actor['id'],day,actor['id'],day)).fetchone():
            fail(409,'ATTENDANCE_DAY_COMPLETE','Attendance is already recorded for this day')
        if latest(conn,actor['id'],day):fail(409,'ATTENDANCE_DAY_COMPLETE','An approved attendance adjustment already exists for this day')
        shift=assigned_shift(conn,actor['id'],day,person['branch_id']) or {}
        photo=conn.execute("SELECT * FROM attendance_selfie_uploads WHERE id=%s AND employee_id=%s FOR UPDATE",(body.selfie_upload_id,actor["id"])).fetchone()
        if not photo or conn.execute("SELECT clock_timestamp() >= %s AS expired",(photo["expires_at"],)).fetchone()["expired"]:
            fail(422,"SELFIE_REQUIRED","Capture/upload a valid owned selfie again")
        if conn.execute("SELECT id FROM attendance WHERE selfie_upload_id=%s",(photo["id"],)).fetchone(): fail(409,"SELFIE_USED","Capture a new selfie")
        rule=location_rule(conn,actor["id"])
        if body.location is None and rule!="OFF":fail(422,"LOCATION_REQUIRED","Turn on location to punch in")
        loc=body.location.model_dump() if body.location else None;exempt=loc is None
        row=conn.execute("""INSERT INTO attendance(employee_id,punched_in_at,selfie_storage_key,selfie_upload_id,in_lat,in_lon,in_location,attendance_date,attendance_timezone,shift_start_at,shift_end_at,shift_label,location_exempt)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(actor["id"],stamp,photo["storage_key"],photo["id"],loc["latitude"] if loc else None,loc["longitude"] if loc else None,Jsonb(loc) if loc else None,day,zone,shift.get("starts_at"),shift.get("ends_at"),shift.get("label"),exempt)).fetchone()
        save_place(conn,row["id"],"IN",body.place)
        if offline:save_offline(conn,row["id"],"IN",stamp)
        command_id=uuid4();event(conn,actor,row["id"],"PUNCH_IN",stamp,command_id,loc)
        return record_command(conn,actor,"PUNCH_IN",idempotency_key,fingerprint,view(conn,row["id"],person),command_id)

@router.post("/{attendance_id}/duty-report",status_code=201)
def submit_report(attendance_id: UUID,body: Duty,idempotency_key: UUID=Header(),actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor,write=True)
        fingerprint,old=receipt(conn,actor,"DUTY_REPORT",idempotency_key,{"id":str(attendance_id),**body.model_dump()})
        if old:return old
        view(conn,attendance_id,person)
        fail(410,"DUTY_REPORT_RETIRED","Duty reporting is retired. Punch Out requires only a fresh location. Historical reports remain available.")

@router.post("/{attendance_id}/punch-out")
def punch_out(attendance_id: UUID,body: PunchOut,idempotency_key: UUID=Header(),actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor,write=True)
        fingerprint,old=receipt(conn,actor,"PUNCH_OUT",idempotency_key,{"id":str(attendance_id),**body.model_dump()})
        if old:return old
        row=own_open(conn,attendance_id,person)
        unpaid_period(conn,person['id'],row['attendance_date'])
        stamp,offline=punch_time(conn,body.captured_at)
        if stamp<row["punched_in_at"]:fail(422,"PUNCH_OUT_BEFORE_IN","Punch out time is before punch in. Check the phone's date and time.")
        if row.get("location_exempt"):loc=None
        elif body.location is None:fail(422,"LOCATION_REQUIRED","Turn on location to punch out")
        else:loc=body.location.model_dump()
        from .settings import get as setting
        saved=setting(conn,'attendance')['punch_out_min_minutes']  # Settings first, then the old environment value
        minimum=saved*60 if saved is not None else int(os.environ.get("PUNCH_OUT_MIN_SECONDS","300"))
        if minimum>0 and 0<=(stamp-row["punched_in_at"]).total_seconds()<minimum:
            fail(409,"PUNCH_OUT_TOO_SOON",f"Punch out is available {max(1,minimum//60)} minutes after punch in")
        conn.execute("UPDATE attendance SET punched_out_at=%s,out_lat=%s,out_lon=%s,out_location=%s WHERE id=%s",
            (stamp,loc["latitude"] if loc else None,loc["longitude"] if loc else None,Jsonb(loc) if loc else None,attendance_id))
        save_place(conn,attendance_id,"OUT",body.place)
        if offline:save_offline(conn,attendance_id,"OUT",stamp)
        command_id=uuid4();event(conn,actor,attendance_id,"PUNCH_OUT",stamp,command_id,loc)
        return record_command(conn,actor,"PUNCH_OUT",idempotency_key,fingerprint,view(conn,attendance_id,person),command_id,status=200)

def history(conn,person,q,employee_id,state,since,until,limit,offset):
    clauses=[];args=[]
    if person["role"]=="EMPLOYEE": employee_id=person["id"]
    if person["role"]=="LOCATION_ADMIN":
        if employee_id:employee_scope(conn,person,employee_id)
        scope,values=clause(person,"a.branch_id");clauses.append(scope);args.extend(values)
    if employee_id:clauses.append("a.employee_id=%s");args.append(employee_id)
    if q:
        clauses.append("e.name ILIKE %s");args.append("%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%")
    if state=="OPEN":clauses.append("a.punched_out_at IS NULL")
    if state=="CLOSED":clauses.append("a.punched_out_at IS NOT NULL")
    if state=="REPORT_PENDING":clauses.append("false") # Deprecated filter: there is no report prerequisite.
    if since:clauses.append("a.punched_in_at>=%s");args.append(since)
    if until:clauses.append("a.punched_in_at<%s");args.append(until)
    ids=conn.execute("SELECT a.id FROM attendance a JOIN employees e ON e.id=a.employee_id"+
        (" WHERE "+" AND ".join(clauses) if clauses else "")+" ORDER BY a.punched_in_at DESC,a.id DESC LIMIT %s OFFSET %s",(*args,limit,offset)).fetchall()
    return [view(conn,row["id"],person) for row in ids]

@router.get("/me/history")
def own_history(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),actor=Depends(current_employee)):
    with database() as conn:
        person=live(conn,actor)
        if person["role"]!="EMPLOYEE":fail(403,"EMPLOYEE_REQUIRED","Employee access required")
        return history(conn,person,"",None,None,None,None,limit,offset)

@router.get("/admin/records")
def monitoring(q:str=Query("",max_length=150),employee_id:UUID|None=None,state:Literal["OPEN","CLOSED","REPORT_PENDING"]|None=None,
    since:datetime|None=None,until:datetime|None=None,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),actor=Depends(current_employee)):
    if any(t is not None and t.tzinfo is None for t in (since,until)):fail(422,"TIMEZONE_REQUIRED","Use timestamps with an explicit timezone")
    if since and until and since>=until:fail(422,"DATE_RANGE","End must be after start")
    with database() as conn:
        person=live(conn,actor)
        if not is_admin(person):fail(403,"ADMIN_REQUIRED","Admin attendance monitoring access required")
        return history(conn,person,q,employee_id,state,since,until,limit,offset)

@router.get("/{attendance_id}")
def detail(attendance_id:UUID,actor=Depends(current_employee)):
    with database() as conn:return view(conn,attendance_id,live(conn,actor))

@router.get("/{attendance_id}/duty-report")
def report_detail(attendance_id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        view(conn,attendance_id,live(conn,actor))
        row=conn.execute("SELECT * FROM duty_reports WHERE attendance_id=%s",(attendance_id,)).fetchone()
        if not row:fail(404,"REPORT_NOT_FOUND","No report has been submitted")
        return row

@router.get("/{attendance_id}/events")
def events(attendance_id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        view(conn,attendance_id,live(conn,actor))
        return conn.execute("SELECT id,kind,occurred_at,location,report_id FROM attendance_events WHERE attendance_id=%s ORDER BY occurred_at,id",(attendance_id,)).fetchall()

@router.get("/{attendance_id}/selfie")
def selfie(attendance_id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        view(conn,attendance_id,live(conn,actor))
        key=conn.execute("SELECT selfie_storage_key FROM attendance WHERE id=%s",(attendance_id,)).fetchone()["selfie_storage_key"]
        path=(media_root()/key).resolve()
        if not path.is_relative_to(media_root()) or not path.is_file():fail(404,"PHOTO_UNAVAILABLE","Selfie unavailable")
        audit(conn,actor["id"],"ATTENDANCE_SELFIE_VIEWED",attendance_id)
    return FileResponse(path,media_type="image/jpeg",headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
