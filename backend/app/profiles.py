import json
from fastapi import APIRouter,Depends,HTTPException,Response
from .db import database
from .security import current_employee
from .joining import decrypt
router=APIRouter(prefix='/api/v1/profile',tags=['own profile'])
@router.get('')
def own(actor=Depends(current_employee)):
    with database() as conn:
        row=conn.execute("SELECT j.*,e.employee_code,e.date_of_birth FROM employees e LEFT JOIN joining_records j ON j.employee_id=e.id WHERE e.id=%s",(actor['id'],)).fetchone()
        base={'name':actor['name'],'employee_code':actor['employee_code'],'email':actor['email'],'branch_name':(conn.execute('SELECT name FROM branches WHERE id=%s',(actor['branch_id'],)).fetchone() or {}).get('name',''),'mobile':'','designation':'','photo_available':False,'date_of_birth':row['date_of_birth'] if row else None}
        if row['encrypted_profile']:
            profile=json.loads(decrypt(row['encrypted_profile'],row['id']));base.update(mobile=profile.get('mobile',''),designation=profile.get('designation',''),photo_available=bool(conn.execute("SELECT 1 FROM joining_documents WHERE joining_id=%s AND kind='PHOTO'",(row['id'],)).fetchone()))
        return base
@router.get('/photo')
def photo(actor=Depends(current_employee)):
    with database() as conn:
        row=conn.execute("SELECT d.* FROM joining_documents d JOIN joining_records j ON j.id=d.joining_id WHERE j.employee_id=%s AND d.kind='PHOTO' ORDER BY d.created_at DESC,d.id DESC LIMIT 1",(actor['id'],)).fetchone()
        if not row:raise HTTPException(404,'Profile photograph unavailable')
        return Response(decrypt(row['encrypted_content'],row['id']),media_type='image/jpeg')
