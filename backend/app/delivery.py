"""Durable approval outbox. Test adapter is the safe default; SMTP acceptance is not inbox delivery."""
import hashlib
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .report_pdf import generate_pdf

class SafeRetry(Exception): pass
class PermanentFailure(Exception): pass
class UncertainDelivery(Exception): pass

def media_root():return Path(os.environ.get('ATTENDANCE_MEDIA_ROOT','./private-media')).resolve()
def private_path(key):
    base=media_root()/'approved-reports';path=(base/key).resolve()
    if path.parent!=base:raise ValueError('Invalid PDF reference')
    return path

def atomic_write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(uuid4().hex+'.tmp')
    try:
        fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)

def attempt_event(conn,job,kind,**details):
    conn.execute('INSERT INTO delivery_attempt_events(job_id,attempt,kind,details) VALUES(%s,%s,%s,%s)',
                 (job['id'],job['attempts'],kind,Jsonb(details)))

def smtp_send(message,recipient):
    host=os.environ.get('SMTP_HOST','').strip();sender=os.environ.get('SMTP_FROM','').strip()
    if not host or not sender or '\n' in sender or '\r' in sender or '@' not in parseaddr(sender)[1]:
        raise PermanentFailure('SMTP configuration is incomplete')
    tls=os.environ.get('SMTP_SECURITY','starttls')
    if tls not in ('starttls','ssl'):raise PermanentFailure('SMTP_SECURITY must be starttls or ssl')
    client=None
    try:
        port=int(os.environ.get('SMTP_PORT','465' if tls=='ssl' else '587'))
        if tls=='ssl':client=smtplib.SMTP_SSL(host,port,timeout=30,context=ssl.create_default_context())
        else:
            client=smtplib.SMTP(host,port,timeout=30);client.ehlo();client.starttls(context=ssl.create_default_context());client.ehlo()
        username=os.environ.get('SMTP_USERNAME','')
        if username:client.login(username,os.environ.get('SMTP_PASSWORD',''))
    except smtplib.SMTPAuthenticationError:raise PermanentFailure('SMTP authentication rejected')
    except (ssl.SSLError,ValueError,smtplib.SMTPNotSupportedError):raise PermanentFailure('SMTP TLS/configuration failed')
    except (OSError,smtplib.SMTPException):raise SafeRetry('SMTP connection failed before message submission')
    try:
        refused=client.send_message(message,from_addr=parseaddr(sender)[1],to_addrs=[recipient])
        if refused:raise PermanentFailure('Customer recipient refused')
        return 'SENT','SMTP_ACCEPTED' # send_message returned after SMTP DATA acceptance (250).
    except smtplib.SMTPRecipientsRefused as exc:
        if any(400<=code<500 for code,_ in exc.recipients.values()):raise SafeRetry('SMTP temporarily refused recipient')
        raise PermanentFailure('SMTP rejected recipient')
    except (smtplib.SMTPDataError,smtplib.SMTPSenderRefused) as exc:
        if 400<=exc.smtp_code<500:raise SafeRetry('SMTP explicitly rejected message temporarily')
        raise PermanentFailure('SMTP explicitly rejected message')
    except (OSError,smtplib.SMTPException):raise UncertainDelivery('SMTP outcome uncertain; reconcile provider logs before any resend')
    finally:
        if client:
            try:client.close()
            except OSError:pass

def dispatch(adapter,message,job):
    if adapter=='test':
        target=media_root()/'test-mail'/(str(job['id'])+'.eml')
        if not target.exists():atomic_write(target,message.as_bytes())
        return 'TEST_STORED','TEST_ONLY'
    if adapter=='smtp':return smtp_send(message,job['content']['call']['customer_email'])
    raise PermanentFailure('Unsupported EMAIL_ADAPTER; configure test or smtp')

def ensure_pdf(conn,job):
    old=conn.execute('SELECT * FROM report_pdfs WHERE report_id=%s',(job['report_id'],)).fetchone()
    if old:
        path=private_path(old['storage_key'])
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=old['sha256']:raise PermanentFailure('Stored PDF integrity check failed')
        return data
    photos=[]
    for photo in job['content']['photos']:
        row=conn.execute('SELECT storage_key,task_upload_id FROM media WHERE id=%s',(photo['id'],)).fetchone()
        if not row:raise SafeRetry('A referenced service photo is unavailable')
        base=media_root()/'service-photos' if row['task_upload_id'] else media_root()
        path=(base/row['storage_key']).resolve()
        if not path.is_relative_to(base) or not path.is_file():raise SafeRetry('A referenced service photo is unavailable')
        photos.append(path)
    data=generate_pdf(job['content'],job['review'],job['version'],job['submitted_at'],photos)
    key=str(job['report_id'])+'.pdf';atomic_write(private_path(key),data)
    with conn.transaction():
        conn.execute('INSERT INTO report_pdfs(report_id,storage_key,sha256,byte_size) VALUES(%s,%s,%s,%s)',
                     (job['report_id'],key,hashlib.sha256(data).hexdigest(),len(data)))
        conn.execute('UPDATE delivery_jobs SET pdf_storage_key=%s WHERE id=%s',(key,job['id']))
    return data

def process_once(transport=None):
    """One process-wide DB lock prevents concurrent/restarted workers from double sending."""
    with psycopg.connect(os.environ['DATABASE_URL'],autocommit=True,row_factory=dict_row,connect_timeout=5) as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(4312045) AS locked').fetchone()['locked']:return False
        try:
            # A dead worker may have handed the message to SMTP. Never blindly retry that attempt.
            with conn.transaction():
                stale=conn.execute("SELECT * FROM delivery_jobs WHERE managed_version=1 AND status='PROCESSING' FOR UPDATE").fetchall()
                for row in stale:
                    sending=conn.execute("SELECT 1 FROM delivery_attempt_events WHERE job_id=%s AND attempt=%s AND kind='SENDING'",(row['id'],row['attempts'])).fetchone()
                    state='UNCERTAIN' if sending else 'FAILED'
                    conn.execute('UPDATE delivery_jobs SET status=%s,last_error=%s WHERE id=%s',
                                 (state,'Worker interrupted; provider reconciliation required' if sending else 'Worker interrupted before submission',row['id']))
                    attempt_event(conn,row,'RECOVERED',status=state)
            with conn.transaction():
                job=conn.execute("""SELECT j.*,r.id AS report_id,r.content,r.version,r.submitted_at,
                  v.reviewer_name,v.reviewed_at,v.remarks FROM delivery_jobs j JOIN report_reviews v ON v.id=j.review_id
                  JOIN service_reports r ON r.id=v.report_id WHERE j.managed_version=1 AND v.decision='APPROVED'
                  AND j.status IN ('QUEUED','FAILED') AND j.attempts<5 AND j.next_attempt_at<=clock_timestamp()
                  ORDER BY j.next_attempt_at,j.id LIMIT 1 FOR UPDATE OF j""").fetchone()
                if not job:return False
                adapter=job['adapter'] or os.environ.get('EMAIL_ADAPTER','test')
                conn.execute("UPDATE delivery_jobs SET status='PROCESSING',attempts=attempts+1,adapter=%s,attempt_started_at=clock_timestamp() WHERE id=%s",(adapter,job['id']))
                job['attempts']+=1;job['adapter']=adapter
                attempt_event(conn,job,'STARTED',adapter=adapter)
            job['review']={key:job[key] for key in ('reviewer_name','reviewed_at','remarks')}
            handed_off=False
            try:
                data=ensure_pdf(conn,job)
                message=EmailMessage();message['Subject']='Grazetech Workforce | Approved Service Report '+job['content']['call']['call_number']
                message['From']=os.environ.get('SMTP_FROM','service-reports@example.invalid')
                message['To']=job['content']['call']['customer_email']
                domain=os.environ.get('EMAIL_MESSAGE_DOMAIN','example.invalid')
                if not domain or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-' for c in domain):raise PermanentFailure('Invalid EMAIL_MESSAGE_DOMAIN')
                message['Message-ID']=f"<eafs-{job['id']}@{domain}>"
                message.set_content('Grazetech Workforce — Your Workforce. Connected.\n\nPlease find attached the approved service report for your service call.\n')
                message.add_attachment(data,maintype='application',subtype='pdf',filename=job['content']['call']['call_number']+'-service-report.pdf')
                with conn.transaction():attempt_event(conn,job,'SENDING',message_id=message['Message-ID'])
                handed_off=True
                status,confirmation=(transport or dispatch)(job['adapter'],message,job)
                if status not in ('SENT','TEST_STORED'):raise UncertainDelivery('Adapter did not confirm acceptance')
                with conn.transaction():
                    conn.execute("UPDATE delivery_jobs SET status=%s,provider_message_id=%s,last_error=NULL,sent_at=CASE WHEN %s='SENT' THEN clock_timestamp() ELSE NULL END WHERE id=%s",
                                 (status,message['Message-ID'],status,job['id']))
                    attempt_event(conn,job,'RESULT',status=status,confirmation=confirmation)
            except Exception as exc:
                if isinstance(exc,UncertainDelivery) or (handed_off and not isinstance(exc,(SafeRetry,PermanentFailure))):state='UNCERTAIN'
                elif isinstance(exc,PermanentFailure) or job['attempts']>=5:state='BLOCKED'
                else:state='FAILED'
                # Store only controlled messages, never SMTP credentials/provider response bodies/private paths.
                reason=str(exc) if isinstance(exc,(SafeRetry,PermanentFailure,UncertainDelivery)) else 'Processing failed; inspect restricted operational logs'
                with conn.transaction():
                    conn.execute("UPDATE delivery_jobs SET status=%s,last_error=%s,next_attempt_at=clock_timestamp()+(%s*interval '1 second') WHERE id=%s",
                                 (state,reason,min(3600,30*(2**(job['attempts']-1))),job['id']))
                    attempt_event(conn,job,'RESULT',status=state,reason=reason)
            return True
        finally:conn.execute('SELECT pg_advisory_unlock(4312045)')

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    while True:
        try:worked=process_once()
        except psycopg.Error:
            worked=False
            if args.once:raise
        if args.once:break
        if not worked:time.sleep(5)
