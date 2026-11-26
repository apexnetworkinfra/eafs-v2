import hashlib
import secrets
from datetime import timedelta
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import database

hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))
SESSION_LIFETIME = timedelta(hours=8)
bearer = HTTPBearer(auto_error=False)

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def verify(encoded, password):
    try:
        return hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False

def unauthorized():
    return HTTPException(401, "Session expired or invalid. Please sign in.", headers={"WWW-Authenticate": "Bearer"})

def current_employee(request:Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or len(credentials.credentials)>256:
        raise unauthorized()
    with database() as conn:
        employee = conn.execute("""SELECT e.id,e.name,e.email,e.role,e.active,e.branch_id,e.employee_code,e.must_change_password,s.id AS session_id
          FROM auth_sessions s JOIN employees e ON e.id=s.employee_id
          WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now() AND e.active AND (e.role<>'LOCATION_ADMIN' OR EXISTS(SELECT 1 FROM branches b WHERE b.id=e.branch_id AND b.active))""",
          (digest(credentials.credentials),)).fetchone()
    if not employee:
        raise unauthorized()
    if employee['must_change_password'] and request.url.path not in ('/api/v1/auth/me','/api/v1/auth/logout','/api/v1/auth/change-password'):
        raise HTTPException(403,'Change your temporary password before using the application')
    return employee

def admin(employee=Depends(current_employee)):
    if employee["role"] not in ("MANAGER","LOCATION_ADMIN"):
        raise HTTPException(403, "Manager or Location HR/Admin access required")
    return employee

def audit(conn, actor_id, action, entity_id):
    conn.execute("INSERT INTO audit_events(actor_id,action,entity_id) VALUES (%s,%s,%s)", (actor_id,action,entity_id))
