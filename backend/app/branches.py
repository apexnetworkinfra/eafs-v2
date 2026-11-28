from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field
from psycopg.errors import UniqueViolation
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin
router=APIRouter(prefix='/api/v1/branches',tags=['branches'])
class BranchInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=200)
    address:str|None=Field(default=None,max_length=1000)
    active:bool=True

def manager(conn,actor):
    if actor['role']!='MANAGER':raise HTTPException(403,'Manager access required')
    require_live_admin(conn,actor)

@router.get('')
def listing(active_only:bool=False,q:str=Query(default="",max_length=200),actor=Depends(current_employee)):
    with database() as conn:
        if actor['role']=='MANAGER':
            return conn.execute("""SELECT b.*,
              (SELECT count(*) FROM employees e WHERE e.branch_id=b.id AND e.active AND e.role='EMPLOYEE') AS employee_count,
              (SELECT e.name FROM employees e WHERE e.branch_id=b.id AND e.active AND e.role='LOCATION_ADMIN') AS location_admin
              FROM branches b WHERE (NOT %s OR b.active) AND strpos(lower(b.name),lower(%s))>0
              ORDER BY lower(b.name),b.id""",(active_only,q.strip())).fetchall()
        return conn.execute('SELECT id,name,address,active,created_at,updated_at FROM branches WHERE id=%s AND active',(actor.get('branch_id'),)).fetchall()

@router.post('',status_code=201)
def create(body:BranchInput,actor=Depends(current_employee)):
    try:
        with database() as conn:
            lock_identity(conn);manager(conn,actor)
            row=conn.execute('INSERT INTO branches(name,address,active,created_by) VALUES(%s,%s,%s,%s) RETURNING *',(body.name,body.address,body.active,actor['id'])).fetchone()
            audit(conn,actor['id'],'BRANCH_CREATED',row['id']);return row
    except UniqueViolation:raise HTTPException(409,'Branch name is already registered')

@router.put('/{branch_id}')
def update(branch_id:UUID,body:BranchInput,actor=Depends(current_employee)):
    try:
        with database() as conn:
            lock_identity(conn);manager(conn,actor)
            if not body.active and conn.execute('SELECT 1 FROM employees WHERE branch_id=%s AND active LIMIT 1',(branch_id,)).fetchone():
                raise HTTPException(409,'Branch has active accounts. Reassignment/transfer is not available yet; deactivation is blocked.')
            row=conn.execute('UPDATE branches SET name=%s,address=%s,active=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(body.name,body.address,body.active,branch_id)).fetchone()
            if not row:raise HTTPException(404,'Branch unavailable')
            audit(conn,actor['id'],'BRANCH_UPDATED',branch_id);return row
    except UniqueViolation:raise HTTPException(409,'Branch name is already registered')

class GeofenceInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    latitude:float|None=Field(default=None,ge=-90,le=90)
    longitude:float|None=Field(default=None,ge=-180,le=180)
    geofence_m:int|None=Field(default=None,ge=20,le=5000)  # empty: the default office radius from Settings

@router.put('/{branch_id}/geofence')
def geofence(branch_id:UUID,body:GeofenceInput,actor=Depends(current_employee)):
    """Office location for distance and the "Out of range" tag (Manager only). Punches are never blocked by it."""
    if (body.latitude is None)!=(body.longitude is None):raise HTTPException(422,'Enter both latitude and longitude, or neither')
    with database() as conn:
        lock_identity(conn);manager(conn,actor)
        row=conn.execute('UPDATE branches SET latitude=%s,longitude=%s,geofence_m=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',
            (body.latitude,body.longitude,body.geofence_m or __import__('app.settings',fromlist=['get']).get(conn,'attendance')['default_geofence_m'],branch_id)).fetchone()
        if not row:raise HTTPException(404,'Branch unavailable')
        audit(conn,actor['id'],'BRANCH_GEOFENCE_UPDATED',branch_id);return row

@router.get('/geo/search')
def geo_search(q:str=Query(min_length=3,max_length=150),actor=Depends(current_employee)):
    """Address search for setting an office location (OpenStreetMap Nominatim, India only). Manager only."""
    import json,urllib.parse,urllib.request
    with database() as conn:manager(conn,actor)
    url='https://nominatim.openstreetmap.org/search?'+urllib.parse.urlencode({'q':q,'format':'jsonv2','limit':6,'countrycodes':'in','addressdetails':0})
    req=urllib.request.Request(url,headers={'User-Agent':'GrazetechWorkforce/1.0 (https://attendance.grazetech.in)','Accept-Language':'en'})
    try:
        with urllib.request.urlopen(req,timeout=8) as res:data=json.loads(res.read().decode())
    except Exception:
        raise HTTPException(503,'Address search is unavailable right now. Use "Use my current location" or enter coordinates.')
    return [{'name':r.get('display_name'),'latitude':float(r['lat']),'longitude':float(r['lon'])} for r in data if r.get('lat') and r.get('lon')]

@router.get('/legacy-review')
def review(actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor)
        return conn.execute('SELECT r.*,e.name,e.email FROM legacy_branch_review r JOIN employees e ON e.id=r.employee_id WHERE resolved_at IS NULL AND e.active ORDER BY e.name').fetchall()

@router.get('/selection')
def selection(actor=Depends(current_employee)):
    if actor['role'] not in ('MANAGER','LOCATION_ADMIN'):raise HTTPException(403,'Administrative access required')
    with database() as conn:
        require_live_admin(conn,actor)
        return conn.execute("SELECT id,name,address,active FROM branches WHERE active AND (%s OR id=%s) ORDER BY lower(name),id",(actor['role']=='MANAGER',actor.get('branch_id'))).fetchall()

@router.get('/{branch_id}')
def detail(branch_id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor)
        row=conn.execute("""SELECT b.*,
          (SELECT count(*) FROM employees e WHERE e.branch_id=b.id AND e.active AND e.role='EMPLOYEE') AS employee_count,
          (SELECT e.name FROM employees e WHERE e.branch_id=b.id AND e.active AND e.role='LOCATION_ADMIN') AS location_admin
          FROM branches b WHERE b.id=%s""",(branch_id,)).fetchone()
        if not row:raise HTTPException(404,'Branch unavailable')
        return row

@router.post('/{branch_id}/activate')
def activate(branch_id:UUID,actor=Depends(current_employee)):
    return change_status(branch_id,True,actor)

@router.post('/{branch_id}/deactivate')
def deactivate(branch_id:UUID,actor=Depends(current_employee)):
    return change_status(branch_id,False,actor)

def change_status(branch_id,active,actor):
    with database() as conn:
        lock_identity(conn);manager(conn,actor)
        if not active and conn.execute('SELECT 1 FROM employees WHERE branch_id=%s AND active LIMIT 1',(branch_id,)).fetchone():
            raise HTTPException(409,'Branch has active accounts. Reassignment/transfer is not available yet; deactivation is blocked.')
        row=conn.execute('UPDATE branches SET active=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(active,branch_id)).fetchone()
        if not row:raise HTTPException(404,'Branch unavailable')
        audit(conn,actor['id'],'BRANCH_ACTIVATED' if active else 'BRANCH_DEACTIVATED',branch_id)
        return row
