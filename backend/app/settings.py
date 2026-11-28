"""Step 7: company-wide settings stored in the database (Manager only). Every change is logged.

company     name / address / contact line used on PDFs (falls back to the built-in Grazetech defaults)
attendance  punch-out minimum minutes, default office radius, branch transfers on/off
leave       CL / SL / EL per year and the EL carry-forward maximum, from a calendar year onwards
logo        PNG or JPEG shown on payslips, letters and reports
"""
import hashlib,io,os,tempfile
from decimal import Decimal
from pathlib import Path
from fastapi import APIRouter,Depends,HTTPException,Request,Response
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin
from .correction_policy import organization_today

router=APIRouter(prefix='/api/v1/settings',tags=['settings'])
DEFAULTS={'company':{'name':'','address':'','contact':''},
          'attendance':{'punch_out_min_minutes':None,'default_geofence_m':150,'branch_transfers_enabled':False},
          'expenses':{'limits':{}},
          'face':{'enabled':False,'strictness':'NORMAL'}}
LEAVE_DEFAULT={'cl':Decimal(12),'sl':Decimal(6),'el':Decimal(12),'el_carry_max':Decimal(6),'from_year':None}
LOGO_MAX=1024*1024

class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Company(Model):
    name:str=Field(default='',max_length=150)
    address:str=Field(default='',max_length=500)
    contact:str=Field(default='',max_length=200)
class Attendance(Model):
    punch_out_min_minutes:int=Field(ge=0,le=240)
    default_geofence_m:int=Field(ge=20,le=5000)
    branch_transfers_enabled:bool
class ExpenseLimits(Model):
    limits:dict[Literal['TRAVEL','FUEL','FOOD','LODGING','PARTS','OTHER'],Decimal|None]
class Face(Model):
    enabled:bool
    strictness:Literal['RELAXED','NORMAL','STRICT']
class Leave(Model):
    from_year:int=Field(ge=2000,le=2100)
    cl:Decimal=Field(ge=0,le=365)
    sl:Decimal=Field(ge=0,le=365)
    el:Decimal=Field(ge=0,le=365)
    el_carry_max:Decimal=Field(ge=0,le=365)

def get(conn,key):
    row=conn.execute('SELECT value FROM app_settings WHERE key=%s',(key,)).fetchone()
    return {**DEFAULTS[key],**(row['value'] if row else {})}

def read(key):
    """For code without a connection (PDF branding). Falls back to defaults if the database is unavailable."""
    try:
        with database() as conn:return get(conn,key)
    except Exception:return dict(DEFAULTS[key])

def leave_policy(conn,year):
    row=conn.execute('SELECT * FROM leave_policies WHERE from_year<=%s ORDER BY from_year DESC,seq DESC LIMIT 1',(year,)).fetchone()
    return {k:row[k] for k in ('cl','sl','el','el_carry_max','from_year')} if row else dict(LEAVE_DEFAULT)

def logo_file():
    """Path of the uploaded logo (cached in a temp file keyed by its hash), or None."""
    try:
        with database() as conn:row=conn.execute('SELECT content,mime,sha256 FROM company_logo WHERE id=1').fetchone()
    except Exception:return None
    if not row:return None
    path=Path(tempfile.gettempdir())/f"gw-logo-{row['sha256'][:16]}{'.png' if row['mime']=='image/png' else '.jpg'}"
    if not path.exists():
        tmp=path.with_suffix('.tmp'+str(os.getpid()));tmp.write_bytes(bytes(row['content']));os.replace(tmp,path)
    return str(path)

def manager(conn,actor):
    if actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager can change settings')
    lock_identity(conn);require_live_admin(conn,actor)

def save(conn,actor,key,value):
    old=conn.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,)).fetchone()
    conn.execute("""INSERT INTO app_settings(key,value,updated_by) VALUES(%s,%s,%s)
      ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_by=EXCLUDED.updated_by,updated_at=clock_timestamp()""",(key,Jsonb(value),actor['id']))
    history=conn.execute('INSERT INTO app_settings_history(key,old_value,new_value,changed_by) VALUES(%s,%s,%s,%s) RETURNING id',(key,Jsonb(old['value']) if old else None,Jsonb(value),actor['id'])).fetchone()
    audit(conn,actor['id'],'SETTINGS_'+key.upper()+'_UPDATED',history['id'])
    return get(conn,key)

@router.get('')
def current(actor=Depends(current_employee)):
    with database() as conn:
        if actor['role']!='MANAGER':raise HTTPException(403,'Only the Manager can see settings')
        require_live_admin(conn,actor);year=organization_today(conn).year
        logo=conn.execute('SELECT mime,updated_at FROM company_logo WHERE id=1').fetchone()
        policies=conn.execute('SELECT p.*,e.name AS created_by_name FROM leave_policies p JOIN employees e ON e.id=p.created_by ORDER BY from_year DESC,seq DESC LIMIT 20').fetchall()
        history=conn.execute('SELECT h.key,h.old_value,h.new_value,h.changed_at,e.name AS changed_by_name FROM app_settings_history h JOIN employees e ON e.id=h.changed_by ORDER BY seq DESC LIMIT 20').fetchall()
        from .face import MODELS
        root=Path(os.environ.get('FACE_MODEL_DIR','/srv/models'))
        face={**get(conn,'face'),'models_installed':all((root/f).is_file() for f,_ in MODELS.values())}
        return jsonable_encoder({'company':get(conn,'company'),'attendance':get(conn,'attendance'),'expenses':get(conn,'expenses'),'face':face,'leave':leave_policy(conn,year),'leave_next':leave_policy(conn,year+1),
                'leave_history':policies,'logo':{'present':bool(logo),**(logo or {})},'history':history,'year':year,
                'env_punch_out_min_minutes':int(os.environ.get('PUNCH_OUT_MIN_SECONDS','300'))//60})

@router.put('/company')
def company(body:Company,actor=Depends(current_employee)):
    with database() as conn:manager(conn,actor);return save(conn,actor,'company',body.model_dump())

@router.put('/attendance')
def attendance(body:Attendance,actor=Depends(current_employee)):
    with database() as conn:manager(conn,actor);return save(conn,actor,'attendance',body.model_dump())

@router.put('/expenses')
def expenses(body:ExpenseLimits,actor=Depends(current_employee)):
    for v in body.limits.values():
        if v is not None and (v<=0 or v>1000000):raise HTTPException(422,'A monthly limit must be above ₹ 0, or empty for no limit.')
    with database() as conn:manager(conn,actor);return save(conn,actor,'expenses',jsonable_encoder({'limits':{k:(str(v) if v is not None else None) for k,v in body.limits.items()}}))

@router.put('/face')
def face(body:Face,actor=Depends(current_employee)):
    with database() as conn:manager(conn,actor);return save(conn,actor,'face',body.model_dump())

@router.post('/leave',status_code=201)
def leave(body:Leave,actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor)
        if body.from_year<organization_today(conn).year:raise HTTPException(422,'Leave numbers can change from this year or a later year, not for past years.')
        for name in ('cl','sl','el','el_carry_max'):
            if (getattr(body,name)*2)%1:raise HTTPException(422,'Use whole or half days.')
        row=conn.execute('INSERT INTO leave_policies(from_year,cl,sl,el,el_carry_max,created_by) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(body.from_year,body.cl,body.sl,body.el,body.el_carry_max,actor['id'])).fetchone()
        audit(conn,actor['id'],'LEAVE_POLICY_SET',row['id']);return jsonable_encoder(row)

@router.put('/logo')
@router.post('/logo')
async def upload_logo(request:Request,actor=Depends(current_employee)):
    mime=(request.headers.get('content-type') or '').split(';')[0].strip().lower()
    if mime not in ('image/png','image/jpeg'):raise HTTPException(415,'Upload a PNG or JPEG logo.')
    data=await request.body()
    if not data or len(data)>LOGO_MAX:raise HTTPException(413,'The logo must be at most 1 MB.')
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ('PNG','JPEG') or Image.MIME.get(img.format)!=mime:raise ValueError
            img.verify()
    except Exception:raise HTTPException(422,'This file is not a readable PNG or JPEG image.')
    with database() as conn:
        manager(conn,actor)
        conn.execute("""INSERT INTO company_logo(id,content,mime,sha256,updated_by) VALUES(1,%s,%s,%s,%s)
          ON CONFLICT(id) DO UPDATE SET content=EXCLUDED.content,mime=EXCLUDED.mime,sha256=EXCLUDED.sha256,updated_by=EXCLUDED.updated_by,updated_at=clock_timestamp()""",(data,mime,hashlib.sha256(data).hexdigest(),actor['id']))
        audit(conn,actor['id'],'COMPANY_LOGO_UPLOADED',actor['id'])
        return {'present':True,'mime':mime}

@router.get('/logo')
def get_logo(actor=Depends(current_employee)):
    with database() as conn:
        if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
        row=conn.execute('SELECT content,mime FROM company_logo WHERE id=1').fetchone()
        if not row:raise HTTPException(404,'No logo uploaded')
        return Response(bytes(row['content']),media_type=row['mime'])

@router.delete('/logo')
def remove_logo(actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor);conn.execute('DELETE FROM company_logo WHERE id=1');audit(conn,actor['id'],'COMPANY_LOGO_REMOVED',actor['id'])
        return {'present':False}
