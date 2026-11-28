import secrets
from datetime import date
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg.errors import UniqueViolation
from .db import database
from .authorization import clause,employee_scope,require_branch
from .schemas import EmployeeCreate, EmployeeUpdate, EmployeeView, Login
from .security import (admin, current_employee, digest, hasher, verify, DUMMY_HASH,
                       SESSION_LIFETIME, audit, unauthorized)

router = APIRouter(prefix="/api/v1")
PUBLIC = "must_change_password,id,name,email,role,active,home_branch,branch_id,employee_code,(SELECT name FROM branches WHERE branches.id=employees.branch_id) AS branch_name,(role='EMPLOYEE' AND branch_id IS NULL) AS branch_review_required"
# Serialize identity management with login/logout so deactivation cannot race a new session.
IDENTITY_LOCK = 4312042

def lock_identity(conn):
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (IDENTITY_LOCK,))

def require_live_admin(conn, actor):
    employee = conn.execute("""SELECT e.id,e.role,e.branch_id FROM employees e JOIN auth_sessions s ON s.employee_id=e.id
      WHERE e.id=%s AND e.active AND e.role IN ('MANAGER','LOCATION_ADMIN') AND s.id=%s
      AND s.revoked_at IS NULL AND s.expires_at>now()""", (actor["id"],actor["session_id"])).fetchone()
    if not employee or employee["role"]!=actor["role"] or employee["branch_id"]!=actor.get("branch_id"):
        raise unauthorized()

@router.post("/auth/login")
def login(body: Login, request: Request, response: Response):
    email = (body.identifier or body.email).strip().lower()
    # Transport address, or the single client IP validated by TrustedProxyMiddleware.
    host = request.client.host if request.client else "unknown"
    token = secrets.token_urlsafe(32)
    denied = False
    throttled = False
    result = None
    with database() as conn:
        lock_identity(conn)
        keys = [digest("account:"+email), digest("client:"+host)]
        for key in keys:
            conn.execute("INSERT INTO login_attempts(key_hash) VALUES (%s) ON CONFLICT DO NOTHING", (key,))
            conn.execute("""UPDATE login_attempts SET failures=0,window_start=now()
                WHERE key_hash=%s AND window_start<now()-interval '15 minutes'""", (key,))
        attempts = conn.execute("SELECT failures FROM login_attempts WHERE key_hash=ANY(%s)", (keys,)).fetchall()
        throttled = any(row["failures"]>=10 for row in attempts)
        if not throttled:
            employee = conn.execute("""SELECT * FROM employees WHERE
                (role='EMPLOYEE' AND employee_code=%s) OR
                (lower(email)=%s AND (role<>'EMPLOYEE' OR employee_code IS NULL))""", (email.upper(),email)).fetchone()
            valid = verify(employee["password_hash"] if employee else DUMMY_HASH, body.password)
            if not employee or not valid or not employee["active"] or (employee["role"]=="LOCATION_ADMIN" and not conn.execute("SELECT 1 FROM branches WHERE id=%s AND active",(employee["branch_id"],)).fetchone()):
                denied = True
                conn.execute("UPDATE login_attempts SET failures=failures+1 WHERE key_hash=ANY(%s)", (keys,))
            else:
                if hasher.check_needs_rehash(employee["password_hash"]):
                    conn.execute("UPDATE employees SET password_hash=%s WHERE id=%s", (hasher.hash(body.password), employee["id"]))
                conn.execute("UPDATE login_attempts SET failures=0 WHERE key_hash=%s", (keys[0],))
                session = conn.execute("""INSERT INTO auth_sessions(employee_id,token_hash,expires_at)
                    VALUES (%s,%s,now()+%s) RETURNING id,expires_at""", (employee["id"],digest(token),SESSION_LIFETIME)).fetchone()
                audit(conn, employee["id"], "LOGIN", session["id"])
                result = {"access_token": token, "token_type": "bearer", "expires_at": session["expires_at"],
                          "employee": conn.execute(f"SELECT {PUBLIC} FROM employees WHERE id=%s",(employee["id"],)).fetchone()}
    if throttled:
        raise HTTPException(429, "Too many login attempts. Try again after 15 minutes.", headers={"Retry-After":"900"})
    if denied:
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate":"Bearer"})
    response.headers["Cache-Control"] = "no-store"
    return result

@router.post("/auth/logout", status_code=204)
def logout(employee=Depends(current_employee)):
    with database() as conn:
        lock_identity(conn)
        conn.execute("UPDATE auth_sessions SET revoked_at=now() WHERE id=%s AND revoked_at IS NULL", (employee["session_id"],))
        audit(conn,employee["id"],"LOGOUT",employee["session_id"])
    return Response(status_code=204)

@router.get("/auth/me", response_model=EmployeeView)
def me(employee=Depends(current_employee)):
    with database() as conn:
        return conn.execute(f"SELECT {PUBLIC} FROM employees WHERE id=%s",(employee['id'],)).fetchone()

@router.get("/employees", response_model=list[EmployeeView])
def list_employees(q: str = Query(default="",max_length=150), limit: int = Query(default=50,ge=1,le=100),
                   offset: int = Query(default=0,ge=0), branch_id: UUID | None = None, active_only: bool = False, actor=Depends(admin)):
    # Escape wildcard characters so search behaves as a literal substring.
    term = "%"+q.strip().replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    with database() as conn:
        require_live_admin(conn,actor)
        scoped,args=clause(actor,'branch_id')
        if branch_id:
            if actor['role']=='LOCATION_ADMIN' and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
            scoped+=' AND branch_id=%s';args=(*args,branch_id)
        return conn.execute(f"SELECT {PUBLIC} FROM employees WHERE ({scoped}) AND (NOT %s OR active) AND (name ILIKE %s OR email ILIKE %s) ORDER BY lower(name),id LIMIT %s OFFSET %s",(*args,active_only,term,term,limit,offset)).fetchall()


@router.get("/employees/{employee_id}", response_model=EmployeeView)
def employee_detail(employee_id: UUID, actor=Depends(current_employee)):
    if actor["role"] == "EMPLOYEE" and actor["id"]!=employee_id:
        raise HTTPException(403,"You may view only your own profile")
    with database() as conn:
        employee_scope(conn,actor,employee_id)
        row=conn.execute(f"SELECT {PUBLIC} FROM employees WHERE id=%s", (employee_id,)).fetchone()
    if not row: raise HTTPException(404,"Employee not found")
    return row

@router.post("/employees", response_model=EmployeeView, status_code=201)
def create_employee(body: EmployeeCreate, actor=Depends(admin)):
    password_hash=hasher.hash(body.password)
    try:
        with database() as conn:
            lock_identity(conn)
            require_live_admin(conn,actor)
            if body.role=="MANAGER":raise HTTPException(409,"Only one primary Manager is supported")
            if actor["role"]=="LOCATION_ADMIN" and body.role!="EMPLOYEE":raise HTTPException(403,"Only Manager may manage Location HR/Admin")
            branch=require_branch(conn,body.branch_id)
            if actor["role"]=="LOCATION_ADMIN" and branch!=actor["branch_id"]:raise HTTPException(403,"Branch access denied")
            row=conn.execute(f"""INSERT INTO employees(name,email,password_hash,role,active,home_branch,branch_id)
              VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {PUBLIC}""", (body.name,body.email,password_hash,body.role,body.active,body.home_branch,branch)).fetchone()
            audit(conn,actor["id"],"EMPLOYEE_CREATED",row["id"])
            return row
    except UniqueViolation:
        raise HTTPException(409,"Email address is already registered")

@router.put("/employees/{employee_id}", response_model=EmployeeView)
def update_employee(employee_id: UUID, body: EmployeeUpdate, actor=Depends(admin)):
    password_hash=hasher.hash(body.password) if body.password is not None else None
    try:
        with database() as conn:
            lock_identity(conn)
            require_live_admin(conn,actor)
            existing=conn.execute("SELECT id,role,active,branch_id FROM employees WHERE id=%s FOR UPDATE", (employee_id,)).fetchone()
            if not existing: raise HTTPException(404,"Employee not found")
            employee_scope(conn,actor,employee_id)
            if existing['role']=='MANAGER' and (body.role!='MANAGER' or not body.active or body.branch_id is not None):
                raise HTTPException(409,'Primary Manager cannot be deactivated or demoted')
            if body.role=='MANAGER' and existing['role']!='MANAGER':raise HTTPException(409,'Only one primary Manager is supported')
            if actor['role']=='LOCATION_ADMIN' and (existing['role']!='EMPLOYEE' or body.role!='EMPLOYEE'):
                raise HTTPException(403,'Only Manager may manage privileged accounts')
            branch=body.branch_id if 'branch_id' in body.model_fields_set else existing['branch_id']
            if body.role!='MANAGER':require_branch(conn,branch)
            if existing['branch_id'] is not None and branch!=existing['branch_id']:
                raise HTTPException(409,'Use Branch Transfers to move an employee to another branch (history is kept).')
            if actor['role']=='LOCATION_ADMIN' and branch!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
            row=conn.execute(f"""UPDATE employees SET name=%s,email=%s,role=%s,active=%s,
              password_hash=COALESCE(%s,password_hash),branch_id=%s,home_branch=CASE WHEN %s THEN %s ELSE home_branch END WHERE id=%s RETURNING {PUBLIC}""",
              (body.name,body.email,body.role,body.active,password_hash,branch,'home_branch' in body.model_fields_set,body.home_branch,employee_id)).fetchone()
            # Any security-relevant change revokes all existing sessions immediately.
            if not body.active or body.role!=existing["role"] or password_hash or branch!=existing["branch_id"]:
                conn.execute("UPDATE auth_sessions SET revoked_at=now() WHERE employee_id=%s AND revoked_at IS NULL", (employee_id,))
            if branch is not None:
                conn.execute('UPDATE legacy_branch_review SET resolved_branch_id=%s,resolved_at=clock_timestamp() WHERE employee_id=%s AND resolved_at IS NULL',(branch,employee_id))
            audit(conn,actor["id"],"EMPLOYEE_UPDATED",employee_id)
            return row
    except UniqueViolation:
        raise HTTPException(409,"Email address is already registered")

from pydantic import BaseModel,ConfigDict,Field
class PasswordChange(BaseModel):
    model_config=ConfigDict(extra='forbid')
    current_password:str=Field(min_length=1,max_length=128)
    new_password:str=Field(min_length=12,max_length=128)
    confirmation:str=Field(min_length=12,max_length=128)

@router.post('/auth/change-password',status_code=204)
def change_password(body:PasswordChange,actor=Depends(current_employee)):
    if body.new_password!=body.confirmation:raise HTTPException(422,'Password confirmation does not match')
    if body.new_password==body.current_password:raise HTTPException(422,'Choose a different new password')
    with database() as conn:
        lock_identity(conn)
        row=conn.execute("SELECT e.password_hash FROM employees e JOIN auth_sessions s ON s.employee_id=e.id WHERE e.id=%s AND e.active AND s.id=%s AND s.revoked_at IS NULL AND s.expires_at>now() FOR UPDATE OF e",(actor['id'],actor['session_id'])).fetchone()
        if not row:raise unauthorized()
        if not verify(row['password_hash'],body.current_password):raise HTTPException(403,'Current password is incorrect')
        conn.execute('UPDATE employees SET password_hash=%s,must_change_password=false WHERE id=%s',(hasher.hash(body.new_password),actor['id']))
        conn.execute('UPDATE auth_sessions SET revoked_at=now() WHERE employee_id=%s AND revoked_at IS NULL',(actor['id'],))
        audit(conn,actor['id'],'PASSWORD_CHANGED',actor['id'])
    return Response(status_code=204)

class LocationRuleInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rule:str=Field(pattern='^(OFFICE|FIELD|OFF)$')

@router.get('/employees/{employee_id}/location-rule')
def get_location_rule(employee_id:UUID,actor=Depends(admin)):
    with database() as conn:
        require_live_admin(conn,actor);employee_scope(conn,actor,employee_id)
        return conn.execute('SELECT id AS employee_id,location_rule AS rule FROM employees WHERE id=%s',(employee_id,)).fetchone()

@router.put('/employees/{employee_id}/location-rule')
def set_location_rule(employee_id:UUID,body:LocationRuleInput,actor=Depends(admin)):
    """Office: GPS + office radius. Field: GPS logged, no radius. Off: punch without GPS (selfie still taken)."""
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);employee_scope(conn,actor,employee_id)
        old=conn.execute('SELECT location_rule FROM employees WHERE id=%s FOR UPDATE',(employee_id,)).fetchone()['location_rule']
        if old!=body.rule:
            conn.execute('UPDATE employees SET location_rule=%s WHERE id=%s',(body.rule,employee_id))
            audit(conn,actor['id'],f'LOCATION_RULE_{old}_TO_{body.rule}',employee_id)
        return {'employee_id':employee_id,'rule':body.rule}


class BirthDateInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    date_of_birth:date|None=None

@router.get('/employees/{employee_id}/birth-date')
def get_birth_date(employee_id:UUID,actor=Depends(admin)):
    with database() as conn:
        require_live_admin(conn,actor);employee_scope(conn,actor,employee_id)
        return conn.execute('SELECT id AS employee_id,date_of_birth FROM employees WHERE id=%s',(employee_id,)).fetchone()

@router.put('/employees/{employee_id}/birth-date')
def set_birth_date(employee_id:UUID,body:BirthDateInput,actor=Depends(admin)):
    """Used for automatic birthday wishes. Only HR/Admin can change it."""
    if body.date_of_birth and not date(1940,1,1)<=body.date_of_birth<=date(2015,12,31):raise HTTPException(422,'Enter a valid date of birth')
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);employee_scope(conn,actor,employee_id)
        old=conn.execute('SELECT date_of_birth FROM employees WHERE id=%s FOR UPDATE',(employee_id,)).fetchone()['date_of_birth']
        if old!=body.date_of_birth:
            conn.execute('UPDATE employees SET date_of_birth=%s WHERE id=%s',(body.date_of_birth,employee_id))
            audit(conn,actor['id'],'BIRTH_DATE_CHANGED',employee_id)
        return {'employee_id':employee_id,'date_of_birth':body.date_of_birth}
