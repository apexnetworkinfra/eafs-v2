"""Face match on punch-in: a review flag only. It never blocks or changes a punch.

Models (run on our own server, no cloud API):
  YuNet  face detection    OpenCV Zoo, MIT licence        face_detection_yunet_2023mar.onnx
  SFace  face recognition  OpenCV Zoo, Apache 2.0 licence face_recognition_sface_2021dec.onnx
run with opencv-python-headless (Apache 2.0). Files live in FACE_MODEL_DIR (default /srv/models),
downloaded and checked by ops/fetch_models.py when the image is built.

Privacy (India DPDP Act): nothing is processed without the employee's recorded consent. Only an
encrypted reference photo and an encrypted face signature are kept; both are deleted when consent
is withdrawn or the employee is relieved. Each punch keeps only a score and MATCH / MISMATCH /
NO_FACE. The work happens in the delivery worker, never inside the punch request.
"""
import logging,os
from pathlib import Path
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee,audit
from .identity import lock_identity,require_live_admin

router=APIRouter(prefix='/api/v1/face',tags=['face match'])
log=logging.getLogger('face')
NOTICE_VERSION='2026-11'
NOTICE=('Grazetech uses your face photo only to check that the person punching in is you. '
        'We keep one reference photo and a face signature, encrypted, on our own server. Each punch-in selfie '
        'is compared with it and HR sees only "Face OK" or "Face mismatch". A mismatch never blocks your punch. '
        'You can withdraw consent at any time in Profile; the reference and signature are then deleted. '
        'They are also deleted when you leave Grazetech.')
# SFace cosine similarity; OpenCV's published threshold is 0.363.
THRESHOLDS={'RELAXED':0.30,'NORMAL':0.363,'STRICT':0.45}
MODELS={'detector':('face_detection_yunet_2023mar.onnx','8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
        'recognizer':('face_recognition_sface_2021dec.onnx','0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79')}

class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Consent(Model):
    accept:bool
    notice_version:str=Field(max_length=20)
class Review(Model):
    note:str=Field(default='',max_length=500)

# ---------------------------------------------------------------- engine
_engine={}
def _models():
    if 'pair' not in _engine:
        import cv2
        root=Path(os.environ.get('FACE_MODEL_DIR','/srv/models'))
        det=root/MODELS['detector'][0];rec=root/MODELS['recognizer'][0]
        if not det.is_file() or not rec.is_file():raise RuntimeError('Face model files are not installed')
        _engine['pair']=(cv2.FaceDetectorYN.create(str(det),'',(320,320),0.8,0.3,5000),cv2.FaceRecognizerSF.create(str(rec),''))
    return _engine['pair']

def signature(image_bytes):
    """Face signature (128 float32 values) of the largest face, or None when no face is found."""
    import cv2,numpy as np
    image=cv2.imdecode(np.frombuffer(image_bytes,np.uint8),cv2.IMREAD_COLOR)
    if image is None:return None
    scale=640/max(image.shape[:2])
    if scale<1:image=cv2.resize(image,None,fx=scale,fy=scale)
    detector,recognizer=_models();detector.setInputSize((image.shape[1],image.shape[0]))
    _,faces=detector.detect(image)
    if faces is None or len(faces)==0:return None
    face=max(faces,key=lambda f:f[2]*f[3])
    return recognizer.feature(recognizer.alignCrop(image,face)).astype('float32').flatten()

def similarity(a,b):
    import numpy as np
    return float(np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-9))

def pack(vector,context):
    from .joining import encrypt
    return encrypt(vector.astype('float32').tobytes(),'face:'+str(context))
def unpack(data,context):
    import numpy as np
    from .joining import decrypt
    return np.frombuffer(decrypt(data,'face:'+str(context)),dtype='float32')

# ---------------------------------------------------------------- worker pass
def settings(conn):
    from .settings import get
    s=get(conn,'face');return bool(s.get('enabled')),THRESHOLDS.get(s.get('strictness') or 'NORMAL',THRESHOLDS['NORMAL'])

def run_pass(conn,limit=20):
    """Signs pending references, then checks recent punch-ins. Returns the number of checks made."""
    from .joining import decrypt
    from .attendance import media_root
    enabled,threshold=settings(conn)
    if not enabled:return 0
    for ref in conn.execute("SELECT r.employee_id,r.encrypted_photo FROM face_references r JOIN face_consents c ON c.employee_id=r.employee_id AND c.withdrawn_at IS NULL WHERE r.status='PENDING' LIMIT %s",(limit,)).fetchall():
        vec=signature(decrypt(ref['encrypted_photo'],'face-photo:'+str(ref['employee_id'])))
        conn.execute('UPDATE face_references SET encrypted_signature=%s,status=%s WHERE employee_id=%s',(pack(vec,ref['employee_id']) if vec is not None else None,'READY' if vec is not None else 'NO_FACE',ref['employee_id']))
    done=0
    rows=conn.execute("""SELECT a.id,a.employee_id,a.selfie_storage_key,r.encrypted_signature FROM attendance a
      JOIN face_references r ON r.employee_id=a.employee_id AND r.status='READY'
      JOIN face_consents c ON c.employee_id=a.employee_id AND c.withdrawn_at IS NULL AND c.consented_at<=a.punched_in_at
      WHERE a.punched_in_at>clock_timestamp()-interval '2 days' AND a.selfie_storage_key IS NOT NULL
      AND NOT EXISTS(SELECT 1 FROM face_checks f WHERE f.attendance_id=a.id) ORDER BY a.punched_in_at LIMIT %s""",(limit,)).fetchall()
    for row in rows:
        path=(media_root()/row['selfie_storage_key']).resolve()
        if not path.is_relative_to(media_root()) or not path.is_file():continue
        vec=signature(path.read_bytes())
        if vec is None:result,score='NO_FACE',None
        else:
            score=similarity(vec,unpack(row['encrypted_signature'],row['employee_id']));result='MATCH' if score>=threshold else 'MISMATCH'
        conn.execute('INSERT INTO face_checks(attendance_id,employee_id,result,score,threshold) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(row['id'],row['employee_id'],result,score,threshold))
        done+=1
    return done

def run_once():
    """For the delivery worker. Safe with several workers (advisory lock)."""
    with database() as conn:
        if not conn.execute('SELECT pg_try_advisory_xact_lock(4312077) AS ok').fetchone()['ok']:return 0
        return run_pass(conn)

def erase(conn,employee,reason):
    """Deletes the reference photo + signature and closes consent (withdrawal or relieving)."""
    conn.execute('DELETE FROM face_references WHERE employee_id=%s',(employee,))
    conn.execute('UPDATE face_consents SET withdrawn_at=clock_timestamp(),withdrawn_reason=%s WHERE employee_id=%s AND withdrawn_at IS NULL',(reason,employee))

def checks_for(conn,attendance_ids):
    if not attendance_ids:return {}
    return {r['attendance_id']:r for r in conn.execute('SELECT attendance_id,result,score,reviewed_at,review_note FROM face_checks WHERE attendance_id=ANY(%s)',(attendance_ids,))}

# ---------------------------------------------------------------- API
def own_status(conn,employee):
    consent=conn.execute('SELECT consented_at,notice_version FROM face_consents WHERE employee_id=%s AND withdrawn_at IS NULL',(employee,)).fetchone()
    ref=conn.execute('SELECT source,status,created_at FROM face_references WHERE employee_id=%s',(employee,)).fetchone()
    enabled,_=settings(conn)
    return {'enabled':enabled,'notice':NOTICE,'notice_version':NOTICE_VERSION,'consent':consent,'reference':ref}

@router.get('/me')
def me(actor=Depends(current_employee)):
    from .attendance import live
    with database() as conn:live(conn,actor);return jsonable_encoder(own_status(conn,actor['id']))

@router.post('/me/consent')
def consent(body:Consent,actor=Depends(current_employee)):
    from .attendance import live
    if not body.accept:raise HTTPException(422,'Tick the box to give consent, or close this screen.')
    if body.notice_version!=NOTICE_VERSION:raise HTTPException(409,'The notice changed. Read it again.')
    with database() as conn:
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
        if not conn.execute('SELECT 1 FROM face_consents WHERE employee_id=%s AND withdrawn_at IS NULL',(actor['id'],)).fetchone():
            row=conn.execute('INSERT INTO face_consents(employee_id,notice_version) VALUES(%s,%s) RETURNING id',(actor['id'],NOTICE_VERSION)).fetchone()
            audit(conn,actor['id'],'FACE_CONSENT_GIVEN',row['id'])
        return jsonable_encoder(own_status(conn,actor['id']))

@router.post('/me/withdraw')
def withdraw(actor=Depends(current_employee)):
    from .attendance import live
    with database() as conn:
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
        erase(conn,actor['id'],'WITHDRAWN');audit(conn,actor['id'],'FACE_CONSENT_WITHDRAWN',actor['id'])
        return jsonable_encoder(own_status(conn,actor['id']))

def store_reference(conn,employee,photo,source,actor):
    from .joining import clean_upload,encrypt
    if not conn.execute('SELECT 1 FROM face_consents WHERE employee_id=%s AND withdrawn_at IS NULL',(employee,)).fetchone():
        raise HTTPException(409,'The employee has not given face-match consent in the app yet.')
    data,_=clean_upload(photo,'image/jpeg' if photo[:3]==b'\xff\xd8\xff' else 'image/png',False,800)
    conn.execute("""INSERT INTO face_references(employee_id,source,encrypted_photo,status,created_by) VALUES(%s,%s,%s,'PENDING',%s)
      ON CONFLICT(employee_id) DO UPDATE SET source=EXCLUDED.source,encrypted_photo=EXCLUDED.encrypted_photo,encrypted_signature=NULL,status='PENDING',created_by=EXCLUDED.created_by,created_at=clock_timestamp()""",
      (employee,source,encrypt(data,'face-photo:'+str(employee)),actor['id']))
    audit(conn,actor['id'],'FACE_REFERENCE_SET',employee)

@router.post('/me/reference')
async def my_reference(request:Request,actor=Depends(current_employee)):
    from .attendance import live
    data=await request.body()
    if not data or len(data)>5*1024*1024:raise HTTPException(413,'Take a smaller photo (at most 5 MB).')
    with database() as conn:
        conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(actor['id'],));live(conn,actor)
        store_reference(conn,actor['id'],data,'SELF',actor);return jsonable_encoder(own_status(conn,actor['id']))

def scoped_employee(conn,actor,employee):
    row=conn.execute('SELECT id,branch_id FROM employees WHERE id=%s',(employee,)).fetchone()
    if not row or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Employee unavailable')
    return row

@router.get('/employees/{employee_id}')
def employee_status(employee_id:UUID,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        require_live_admin(conn,actor);scoped_employee(conn,actor,employee_id)
        out=own_status(conn,employee_id);out.pop('notice',None);return jsonable_encoder(out)

@router.post('/employees/{employee_id}/reference-from-joining')
def from_joining(employee_id:UUID,actor=Depends(current_employee)):
    from .joining import decrypt
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);scoped_employee(conn,actor,employee_id)
        doc=conn.execute("""SELECT d.id,d.encrypted_content FROM joining_documents d JOIN joining_records j ON j.id=d.joining_id
          WHERE j.employee_id=%s AND d.kind='PHOTO' ORDER BY d.created_at DESC,d.id DESC LIMIT 1""",(employee_id,)).fetchone()
        if not doc:raise HTTPException(404,'No New Joining photo for this employee. Ask them to take one in the app.')
        store_reference(conn,employee_id,decrypt(doc['encrypted_content'],doc['id']),'JOINING',actor)
        out=own_status(conn,employee_id);out.pop('notice',None);return jsonable_encoder(out)

@router.post('/checks/{attendance_id}/review')
def review(attendance_id:UUID,body:Review|None=None,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':raise HTTPException(403,'Administrator required')
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor)
        row=conn.execute('SELECT f.*,a.branch_id FROM face_checks f JOIN attendance a ON a.id=f.attendance_id WHERE f.attendance_id=%s FOR UPDATE OF f',(attendance_id,)).fetchone()
        if not row or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Face check unavailable')
        if row['reviewed_at']:raise HTTPException(409,'Already reviewed')
        out=conn.execute('UPDATE face_checks SET reviewed_by=%s,reviewed_at=clock_timestamp(),review_note=%s WHERE attendance_id=%s RETURNING attendance_id,result,score,reviewed_at,review_note',(actor['id'],(body or Review()).note,attendance_id)).fetchone()
        audit(conn,actor['id'],'FACE_CHECK_REVIEWED',attendance_id);return jsonable_encoder(out)
