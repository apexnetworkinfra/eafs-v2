"""Push notifications to phones through Firebase Cloud Messaging (HTTP v1).

Phones register their token after login. The delivery worker pushes every new in-app
notification once. The Manager uploads the Firebase service-account key in Settings; it is
stored encrypted. Without it nothing is sent and everything else keeps working.
"""
import base64,json,logging,time
from typing import Literal
import httpx
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import APIRouter,Depends,HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee
from .tasks import live
from .identity import lock_identity,require_live_admin
from .security import audit

router=APIRouter(prefix='/api/v1/push',tags=['push notifications'])
log=logging.getLogger('push')

class Device(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str=Field(min_length=20,max_length=4096)
    app:Literal['EMPLOYEE','ADMIN']='EMPLOYEE'

class Forget(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str=Field(min_length=20,max_length=4096)

@router.post('/devices')
def register(body:Device,actor=Depends(current_employee)):
    with database() as conn:
        actor=live(conn,actor)
        conn.execute('''INSERT INTO push_devices(token,employee_id,app) VALUES(%s,%s,%s)
          ON CONFLICT(token) DO UPDATE SET employee_id=EXCLUDED.employee_id,app=EXCLUDED.app,last_seen_at=clock_timestamp()''',(body.token,actor['id'],body.app))
        return {'registered':True}

@router.post('/devices/remove')
def forget(body:Forget,actor=Depends(current_employee)):
    """Called on sign-out so the next person on this phone does not get your alerts."""
    with database() as conn:
        conn.execute('DELETE FROM push_devices WHERE token=%s AND employee_id=%s',(body.token,actor['id']))
        return {'removed':True}

def _b64(data:bytes)->str:return base64.urlsafe_b64encode(data).rstrip(b'=').decode()

class Sender:
    def __init__(self,account:dict):
        self.account=account;self.project=account['project_id'];self._token=None;self._expires=0
        self.key=serialization.load_pem_private_key(account['private_key'].encode(),password=None)
        self.http=httpx.Client(timeout=15)

    @classmethod
    def from_db(cls,conn):
        from .joining import decrypt
        row=conn.execute("SELECT value FROM secure_settings WHERE name='FIREBASE_SERVICE_ACCOUNT'").fetchone()
        if not row:return None
        try:return cls(json.loads(decrypt(row['value'],'FIREBASE_SERVICE_ACCOUNT')))
        except Exception:
            log.error('Stored Firebase key cannot be used; push disabled until it is uploaded again');return None

    def access_token(self):
        if self._token and time.time()<self._expires-120:return self._token
        now=int(time.time())
        head=_b64(json.dumps({'alg':'RS256','typ':'JWT'}).encode())
        claims=_b64(json.dumps({'iss':self.account['client_email'],'scope':'https://www.googleapis.com/auth/firebase.messaging',
                                'aud':self.account.get('token_uri','https://oauth2.googleapis.com/token'),'iat':now,'exp':now+3600}).encode())
        signed=f'{head}.{claims}'.encode()
        jwt=f'{head}.{claims}.{_b64(self.key.sign(signed,padding.PKCS1v15(),hashes.SHA256()))}'
        r=self.http.post(self.account.get('token_uri','https://oauth2.googleapis.com/token'),data={'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':jwt})
        r.raise_for_status();d=r.json()
        self._token=d['access_token'];self._expires=time.time()+int(d.get('expires_in',3600))
        return self._token

    def send(self,token,title,body,data):
        """True = delivered, False = token is dead (remove it), None = temporary problem."""
        r=self.http.post(f'https://fcm.googleapis.com/v1/projects/{self.project}/messages:send',
            headers={'Authorization':'Bearer '+self.access_token()},
            json={'message':{'token':token,'notification':{'title':title,'body':body},'data':{k:str(v) for k,v in data.items()},
                             'android':{'priority':'high','notification':{'sound':'default'}}}})
        if r.status_code==200:return True
        if r.status_code in (404,) or 'UNREGISTERED' in r.text or ('INVALID_ARGUMENT' in r.text and 'token' in r.text.lower()):return False
        log.warning('Push failed with HTTP %s',r.status_code);return None

TITLES=(('ANNOUNCEMENT','Announcement'),('BIRTHDAY','Birthday 🎂'),('HOLIDAY','Holiday'),('CORRECTION','Attendance correction'),('LEAVE','Leave'),('EXPENSE','Expense claim'),
        ('PAYSLIP','Payslip'),('SHIFT','Attendance'),('MISSED','Attendance'),('SERVICE_REPORT','Service report'),('TASK','Task'),('LEGACY','Task'))

def title_for(kind):
    return next((t for p,t in TITLES if kind.startswith(p)),'Grazetech Workforce')

def push_pending(conn,sender,limit=200):
    """Claims new notifications (last 6 hours) for people with a registered phone and pushes them once."""
    from .notifications import public
    rows=conn.execute('''INSERT INTO notification_push(notification_id)
      SELECT n.id FROM notifications n WHERE n.created_at>clock_timestamp()-interval '6 hours' AND n.read_at IS NULL
       AND EXISTS(SELECT 1 FROM push_devices d WHERE d.employee_id=n.recipient_id)
       AND NOT EXISTS(SELECT 1 FROM notification_push p WHERE p.notification_id=n.id)
      ORDER BY n.seq LIMIT %s ON CONFLICT DO NOTHING RETURNING notification_id''',(limit,)).fetchall()
    sent=0
    for r in rows:
        n=conn.execute('SELECT * FROM notifications WHERE id=%s',(r['notification_id'],)).fetchone()
        message=public(conn,n)['message'];delivered=0
        for d in conn.execute('SELECT token FROM push_devices WHERE employee_id=%s',(n['recipient_id'],)).fetchall():
            try:ok=sender.send(d['token'],title_for(n['kind']),message,{'target':n['target'],'kind':n['kind'],'id':n['id']})
            except httpx.HTTPError:ok=None
            if ok:delivered+=1
            elif ok is False:conn.execute('DELETE FROM push_devices WHERE token=%s',(d['token'],))
        conn.execute('UPDATE notification_push SET delivered=%s WHERE notification_id=%s',(delivered,n['id']))
        sent+=delivered
    return sent


class FirebaseKey(BaseModel):
    model_config=ConfigDict(extra='forbid')
    service_account:str=Field(min_length=100,max_length=20000)  # the downloaded JSON file's text

def manager(conn,actor):
    if actor['role']!='MANAGER':raise HTTPException(403,'Manager access required')
    lock_identity(conn);require_live_admin(conn,actor)

@router.get('/status')
def status(actor=Depends(current_employee)):
    with database() as conn:
        if actor['role']!='MANAGER':raise HTTPException(403,'Manager access required')
        require_live_admin(conn,actor)
        row=conn.execute("SELECT summary,updated_at FROM secure_settings WHERE name='FIREBASE_SERVICE_ACCOUNT'").fetchone()
        devices=conn.execute("SELECT count(*) FILTER(WHERE app='EMPLOYEE') AS employee,count(*) FILTER(WHERE app='ADMIN') AS admin FROM push_devices").fetchone()
        sent=conn.execute("SELECT count(*) AS n FROM notification_push WHERE delivered>0 AND claimed_at>clock_timestamp()-interval '7 days'").fetchone()['n']
        return {'configured':bool(row),**(row['summary'] if row else {}),'updated_at':row['updated_at'] if row else None,'devices':devices,'sent_7_days':sent}

@router.put('/firebase')
def upload(body:FirebaseKey,actor=Depends(current_employee)):
    from .joining import encrypt
    try:account=json.loads(body.service_account)
    except ValueError:raise HTTPException(422,'This is not the Firebase key file. Upload the .json file from Service accounts.')
    if not isinstance(account,dict) or account.get('type')!='service_account' or not all(account.get(k) for k in ('project_id','private_key','client_email')):
        raise HTTPException(422,'This is not a Firebase service-account key. In Firebase: Project settings > Service accounts > Generate new private key.')
    try:serialization.load_pem_private_key(account['private_key'].encode(),password=None)
    except Exception:raise HTTPException(422,'The private key in this file is damaged. Generate a new private key and upload it again.')
    with database() as conn:
        manager(conn,actor)
        summary={'project_id':account['project_id'],'client_email':account['client_email']}
        conn.execute("""INSERT INTO secure_settings(name,value,summary,updated_by) VALUES('FIREBASE_SERVICE_ACCOUNT',%s,%s,%s)
          ON CONFLICT(name) DO UPDATE SET value=EXCLUDED.value,summary=EXCLUDED.summary,updated_by=EXCLUDED.updated_by,updated_at=clock_timestamp()""",
          (encrypt(json.dumps(account).encode(),'FIREBASE_SERVICE_ACCOUNT'),Jsonb(summary),actor['id']))
        audit(conn,actor['id'],'FIREBASE_KEY_UPLOADED',actor['id'])
        return {'configured':True,**summary}

@router.delete('/firebase')
def remove_key(actor=Depends(current_employee)):
    with database() as conn:
        manager(conn,actor)
        conn.execute("DELETE FROM secure_settings WHERE name='FIREBASE_SERVICE_ACCOUNT'")
        audit(conn,actor['id'],'FIREBASE_KEY_REMOVED',actor['id'])
        return {'configured':False}

_cache={'sender':None,'loaded':0.0}
def push_once():
    """One push pass for the delivery worker (it has internet access). Safe with several workers."""
    with database() as conn:
        if not conn.execute('SELECT pg_try_advisory_xact_lock(4312071) AS ok').fetchone()['ok']:return 0
        if time.time()-_cache['loaded']>300:_cache.update(sender=Sender.from_db(conn),loaded=time.time())
        if not _cache['sender']:return 0
        return push_pending(conn,_cache['sender'])
