"""Encrypted HR onboarding; drafts never create login accounts."""
import base64,io,json,os,re,secrets,warnings
from datetime import date
from decimal import Decimal
from uuid import UUID,uuid4
from fastapi import APIRouter,Depends,HTTPException,Query,Request,Response
from pydantic import BaseModel,ConfigDict,Field,field_validator
from psycopg.errors import UniqueViolation
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image,ImageOps,UnidentifiedImageError
from .db import database
from .security import admin,current_employee,hasher,audit
from .identity import lock_identity,require_live_admin
from .authorization import require_branch
router=APIRouter(prefix='/api/v1/joining',tags=['new joining'])

class Profile(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(default='',max_length=150)
    pan:str=Field(default='',max_length=10)
    aadhaar:str=Field(default='',max_length=12)
    mobile:str=Field(default='',max_length=15)
    email:str=Field(default='',max_length=254)
    branch_id:UUID|None=None
    designation:str=Field(default='',max_length=200)
    address:str=Field(default='',max_length=2000)
    father_name:str=Field(default='',max_length=150)
    mother_name:str=Field(default='',max_length=150)
    joining_date:date|None=None
    previous_employer:str=Field(default='',max_length=200)
    experience:str=Field(default='',max_length=2000)
    graduation_year:int|None=Field(default=None,ge=1900,le=2100)
    daily_rate:Decimal|None=Field(default=None,ge=0,le=1000000,decimal_places=2)
    @field_validator('pan')
    @classmethod
    def pan_valid(cls,v):
        v=v.upper()
        if v and not re.fullmatch('[A-Z]{5}[0-9]{4}[A-Z]',v):raise ValueError('Invalid PAN format')
        return v
    @field_validator('aadhaar')
    @classmethod
    def aadhaar_valid(cls,v):
        if v and not re.fullmatch('[2-9][0-9]{11}',v):raise ValueError('Aadhaar must be 12 digits')
        return v
    @field_validator('mobile')
    @classmethod
    def phone_valid(cls,v):
        if v and not re.fullmatch('[6-9][0-9]{9}',v):raise ValueError('Enter a 10-digit mobile number')
        return v
    @field_validator('email')
    @classmethod
    def email_valid(cls,v):
        if v and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',v):raise ValueError('Invalid email')
        return v.lower()

class Completion(BaseModel):
    model_config=ConfigDict(extra='forbid')
    temporary_password:str=Field(min_length=12,max_length=128)

def cipher():
    try:
        key=base64.urlsafe_b64decode(os.environ['JOINING_DATA_KEY']);assert len(key)==32
        return AESGCM(key)
    except (KeyError,ValueError,AssertionError):raise HTTPException(503,'Secure HR encryption key is not configured')

def encrypt(data,context):
    nonce=secrets.token_bytes(12);return nonce+cipher().encrypt(nonce,data,str(context).encode())
def decrypt(data,context):return cipher().decrypt(bytes(data)[:12],bytes(data)[12:],str(context).encode())

def record(conn,id,actor,lock=False):
    row=conn.execute('SELECT * FROM joining_records WHERE id=%s'+(' FOR UPDATE' if lock else ''),(id,)).fetchone()
    if not row or not (actor['role']=='MANAGER' or actor['role']=='LOCATION_ADMIN' and row['branch_id']==actor.get('branch_id')):raise HTTPException(404,'Joining record unavailable')
    return row

def branch_for(conn,body,actor,existing=None):
    branch=body.branch_id
    if actor['role']=='LOCATION_ADMIN':
        if branch is not None and branch!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch=actor['branch_id']
    if existing and existing['status']=='COMPLETE' and branch!=existing['branch_id']:raise HTTPException(409,'Branch transfers are not available')
    if branch and not (existing and existing['status']=='COMPLETE'):require_branch(conn,branch)
    return branch

def view(conn,row,private=True,actor=None):
    body=json.loads(decrypt(row['encrypted_profile'],row['id']))
    result={'id':row['id'],'status':row['status'],'employee_id':row['employee_id'],'branch_id':row['branch_id'],'name':row['name'],'email':row['email'],'updated_at':row['updated_at']}
    if private:result.update(body)
    if actor and actor['role']!='MANAGER':result.pop('daily_rate',None)
    if row['employee_id']:
        result.update(conn.execute('SELECT employee_code,active FROM employees WHERE id=%s',(row['employee_id'],)).fetchone())
    else:result.update(employee_code=None,active=False)
    result['branch_name']=(conn.execute('SELECT name FROM branches WHERE id=%s',(row['branch_id'],)).fetchone() or {}).get('name','')
    result['documents']=conn.execute('SELECT id,kind,mime,byte_size FROM joining_documents WHERE joining_id=%s ORDER BY created_at,id',(row['id'],)).fetchall()
    return result

@router.get('')
def listing(status:str=Query('DRAFT',pattern='^(DRAFT|COMPLETE)$'),q:str=Query('',max_length=150),branch_id:UUID|None=None,include_inactive:bool=False,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),actor=Depends(admin)):
    with database() as conn:
        require_live_admin(conn,actor)
        if actor['role']=='LOCATION_ADMIN':
            if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
            branch_id=actor['branch_id']
        rows=conn.execute('''SELECT j.* FROM joining_records j LEFT JOIN employees e ON e.id=j.employee_id
          WHERE j.status=%s AND (%s::uuid IS NULL OR j.branch_id=%s) AND (%s OR j.status='DRAFT' OR e.active)
          AND (strpos(lower(j.name),lower(%s))>0 OR strpos(lower(j.email),lower(%s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%s))>0)
          ORDER BY j.updated_at DESC,j.id LIMIT %s OFFSET %s''',(status,branch_id,branch_id,include_inactive,q.strip(),q.strip(),q.strip(),limit+1,offset)).fetchall()
        # Never send PAN, Aadhaar or salary through directory responses.
        return {'records':[view(conn,r,False) for r in rows[:limit]],'has_more':len(rows)>limit}

@router.post('',status_code=201)
def create(body:Profile,actor=Depends(admin)):
    id=uuid4()
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor)
        if actor['role']!='MANAGER' and 'daily_rate' in body.model_fields_set:raise HTTPException(403,'Manager-only salary access')
        branch=branch_for(conn,body,actor)
        payload=body.model_dump(mode='json');payload['branch_id']=str(branch) if branch else None
        row=conn.execute('INSERT INTO joining_records(id,branch_id,name,email,encrypted_profile,created_by) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(id,branch,body.name,body.email,encrypt(json.dumps(payload).encode(),id),actor['id'])).fetchone()
        audit(conn,actor['id'],'JOINING_DRAFT_CREATED',id);return view(conn,row,actor=actor)

@router.get('/{id}')
def detail(id:UUID,actor=Depends(admin)):
    with database() as conn:return view(conn,record(conn,id,actor),actor=actor)

@router.put('/{id}')
def update(id:UUID,body:Profile,actor=Depends(admin)):
    try:
        with database() as conn:
            lock_identity(conn);require_live_admin(conn,actor);old=record(conn,id,actor,True);branch=branch_for(conn,body,actor,old)
            if actor['role']!='MANAGER' and 'daily_rate' in body.model_fields_set:raise HTTPException(403,'Manager-only salary access')
            if old['status']=='COMPLETE':validate_complete(body,conn,id,branch,allow_inactive=True)
            payload=body.model_dump(mode='json');payload['branch_id']=str(branch) if branch else None
            if actor['role']!='MANAGER':payload['daily_rate']=json.loads(decrypt(old['encrypted_profile'],id)).get('daily_rate')
            row=conn.execute('UPDATE joining_records SET branch_id=%s,name=%s,email=%s,encrypted_profile=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(branch,body.name,body.email,encrypt(json.dumps(payload).encode(),id),id)).fetchone()
            if row['employee_id']:conn.execute('UPDATE employees SET name=%s,email=%s WHERE id=%s',(body.name,body.email,row['employee_id']))
            audit(conn,actor['id'],'JOINING_UPDATED',id);return view(conn,row,actor=actor)
    except UniqueViolation:raise HTTPException(409,'Email address is already registered')

def validate_complete(body,conn,id,branch,allow_inactive=False):
    missing=[label for label in ('name','pan','aadhaar','mobile','email') if not getattr(body,label)]
    if not branch:missing.append('branch')
    if not conn.execute("SELECT 1 FROM joining_documents WHERE joining_id=%s AND kind='PHOTO' ORDER BY created_at DESC,id DESC LIMIT 1",(id,)).fetchone():missing.append('photograph')
    if missing:raise HTTPException(422,'Complete required fields: '+', '.join(missing))
    if not allow_inactive:require_branch(conn,branch)

@router.post('/{id}/complete')
def complete(id:UUID,body:Completion,actor=Depends(admin)):
    hashed=hasher.hash(body.temporary_password)
    try:
        with database() as conn:
            lock_identity(conn);require_live_admin(conn,actor);row=record(conn,id,actor,True)
            if row['status']=='COMPLETE':return view(conn,row,actor=actor)
            profile=Profile(**json.loads(decrypt(row['encrypted_profile'],id)));validate_complete(profile,conn,id,row['branch_id'])
            prefix=os.environ.get('EMPLOYEE_ID_PREFIX','')
            if not re.fullmatch('[A-Z][A-Z0-9_-]{0,11}',prefix):raise HTTPException(503,'Configure the approved company Employee ID prefix before completion')
            while True:
                number=conn.execute("SELECT nextval('permanent_employee_number') AS n").fetchone()['n'];code=f'{prefix}{number:06d}'
                if not conn.execute('SELECT 1 FROM employees WHERE employee_code=%s',(code,)).fetchone():break
            employee=conn.execute("INSERT INTO employees(name,email,password_hash,role,active,branch_id,employee_code,must_change_password) VALUES(%s,%s,%s,'EMPLOYEE',true,%s,%s,true) RETURNING id",(profile.name,profile.email,hashed,row['branch_id'],code)).fetchone()
            row=conn.execute("UPDATE joining_records SET status='COMPLETE',employee_id=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *",(employee['id'],id)).fetchone()
            audit(conn,actor['id'],'JOINING_COMPLETED',id);return view(conn,row,actor=actor)
    except UniqueViolation:raise HTTPException(409,'Email or Employee ID is already registered; existing account was not changed')

@router.post('/{id}/documents',status_code=201)
async def upload(id:UUID,request:Request,kind:str=Query(pattern='^(PHOTO|RESUME|EDUCATION|EXPERIENCE|OTHER)$'),actor=Depends(admin)):
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>5242880:raise HTTPException(413,'Document must be at most 5 MB')
    mime=request.headers.get('content-type','')
    if mime in ('image/jpeg','image/png'):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if image.width*image.height>20000000:raise ValueError()
                    clean=ImageOps.exif_transpose(image).convert('RGB');clean.thumbnail((1600,1600));output=io.BytesIO();clean.save(output,'JPEG',quality=88);data=output.getvalue();mime='image/jpeg'
        except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise HTTPException(415,'Upload a valid JPEG or PNG image')
    elif mime=='application/pdf' and kind!='PHOTO':
        try:
            from pypdf import PdfReader
            from pypdf.generic import DictionaryObject,ArrayObject,IndirectObject
            reader=PdfReader(io.BytesIO(data),strict=True)
            if reader.is_encrypted or len(reader.pages)>100:raise ValueError()
            seen=set();budget=[0]
            def inspect(value,depth=0):
                budget[0]+=1
                if depth>80 or budget[0]>50000:raise ValueError()
                if isinstance(value,IndirectObject):
                    identity=(value.idnum,value.generation)
                    if identity in seen:return
                    seen.add(identity);value=value.get_object()
                if isinstance(value,DictionaryObject):
                    if any(str(k) in ('/A','/AA','/OpenAction','/JS','/JavaScript','/EmbeddedFiles','/RichMedia','/XFA','/AcroForm','/Launch') for k in value):raise ValueError()
                    for v in value.values():inspect(v,depth+1)
                elif isinstance(value,ArrayObject):
                    for v in value:inspect(v,depth+1)
            inspect(reader.trailer)
        except Exception:raise HTTPException(415,'Upload a valid passive PDF without scripts, forms or embedded files')
    else:raise HTTPException(415,'Use JPEG/PNG images or passive PDF documents; photograph must be an image')
    if not data:raise HTTPException(422,'Empty document')
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);record(conn,id,actor,True)
        doc=uuid4();conn.execute('INSERT INTO joining_documents(id,joining_id,kind,mime,encrypted_content,byte_size,uploaded_by) VALUES(%s,%s,%s,%s,%s,%s,%s)',(doc,id,kind,mime,encrypt(bytes(data),doc),len(data),actor['id']))
        audit(conn,actor['id'],'JOINING_DOCUMENT_UPLOADED',doc);return {'id':doc,'kind':kind}

@router.get('/{id}/documents/{document_id}')
def download(id:UUID,document_id:UUID,actor=Depends(admin)):
    with database() as conn:
        record(conn,id,actor);doc=conn.execute('SELECT * FROM joining_documents WHERE id=%s AND joining_id=%s',(document_id,id)).fetchone()
        if not doc:raise HTTPException(404,'Document unavailable')
        return Response(decrypt(doc['encrypted_content'],document_id),media_type=doc['mime'],headers={'Content-Disposition':f'attachment; filename="employee-document-{document_id}.{"jpg" if doc["mime"]=="image/jpeg" else "pdf"}"'})

@router.get('/{id}/id-card.pdf')
def id_card(id:UUID,actor=Depends(admin)):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from xml.sax.saxutils import escape
    with database() as conn:
        row=record(conn,id,actor)
        if row['status']!='COMPLETE':raise HTTPException(409,'Complete joining before generating an ID card')
        profile=view(conn,row);photo=conn.execute("SELECT * FROM joining_documents WHERE joining_id=%s AND kind='PHOTO' ORDER BY created_at DESC,id DESC LIMIT 1",(id,)).fetchone()
        if not photo:raise HTTPException(409,'Employee photograph unavailable')
        image=decrypt(photo['encrypted_content'],photo['id'])
    out=io.BytesIO();c=Canvas(out,pagesize=(300,440));c.setFillColorRGB(.04,.12,.24);c.rect(0,350,300,90,fill=1,stroke=0);c.setFillColorRGB(1,1,1)
    def text(value,x,y,size=11,width=264):
        from reportlab.lib.utils import simpleSplit
        c.setFont('Helvetica',size)
        for line in simpleSplit(str(value),'Helvetica',size,width)[:3]:c.drawString(x,y,line);y-=size+3
    logo=os.environ.get('COMPANY_LOGO_PATH')
    if logo:
        try:c.drawImage(logo,18,395,30,30,preserveAspectRatio=True,mask='auto')
        except (OSError,ValueError):raise HTTPException(503,'Configured company logo unavailable')
    text(os.environ.get('COMPANY_NAME') or 'Employee Identification',54 if logo else 18,410,13,228)
    text(os.environ.get('COMPANY_ADDRESS') or 'Company branding not configured',18,378,8)
    c.drawImage(ImageReader(io.BytesIO(image)),100,220,100,120,preserveAspectRatio=True,anchor='c',mask='auto');c.setFillColorRGB(.04,.12,.24)
    text(profile['name'],18,195,14);text(profile['employee_code'],18,145,13);text('Mobile: '+profile['mobile'],18,115);text('Branch: '+profile['branch_name'],18,90)
    c.setFont('Helvetica',8);c.drawString(18,20,'Employee ID Card | 1 / 1');c.showPage();c.save()
    return Response(out.getvalue(),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="employee-id-card-{profile["employee_code"]}.pdf"'})
