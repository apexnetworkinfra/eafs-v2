import io
import os
import smtplib
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch,MagicMock
from concurrent.futures import ThreadPoolExecutor
import psycopg
from psycopg.conninfo import make_conninfo
from pypdf import PdfReader
from app.migrate import migrate
from app.delivery import process_once,SafeRetry,PermanentFailure,UncertainDelivery,smtp_send
import test_tasks as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class ReportTests(unittest.TestCase):
    execute=fixtures.TaskTests.execute;login=fixtures.TaskTests.login;headers=fixtures.TaskTests.headers
    create=fixtures.TaskTests.create;update=fixtures.TaskTests.update;post=fixtures.TaskTests.post
    call=fixtures.TaskTests.call;detail=fixtures.TaskTests.detail;accept=fixtures.TaskTests.accept;photo=fixtures.TaskTests.photo
    branch=fixtures.TaskTests.branch
    setUp=fixtures.TaskTests.setUp

    def submit(self,call=None,token=None,key=None):
        call=call or self.call();self.accept(call)
        body={'work_performed':'Consolidated service work','findings':'Scanner feed issue confirmed',
              'resolution_status':'COMPLETED','resolution':'Replaced roller and tested','remarks':'Synthetic test data'}
        return self.post('/'+call['id']+'/reports',body,token or self.lead_token,key)

    def ready(self,photos=False):
        call=self.call(photos_required=photos);self.accept(call);self.accept(call,self.support_token)
        body=self.work.copy()
        if photos:body['photo_ids']=[self.photo(call).json()['id']]
        self.assertEqual(self.post('/'+call['id']+'/work',body,self.lead_token).status_code,201)
        if not photos:self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.support_token).status_code,201)
        response=self.submit(call);self.assertEqual(response.status_code,201,response.text)
        return call,response.json()

    def review(self,call,report,decision='APPROVED',remarks='',token=None,key=None):
        return self.post('/'+call['id']+'/reports/'+report['id']+'/review',{'decision':decision,'remarks':remarks},token,key)

    def reports(self,call,token=None):
        return self.client.get('/api/v1/tasks/'+call['id']+'/reports',headers=self.headers(token))

    def job(self):return self.execute('SELECT status,attempts,sent_at FROM delivery_jobs')[0]

    def test_lead_consolidated_report_includes_all_work(self):
        call,report=self.ready();content=self.reports(call).json()[0]['content']
        self.assertEqual(len(content['work_history']),2)
        self.assertEqual({w['engineer_id'] for w in content['work_history']},{self.lead['id'],self.support['id']})
        self.assertEqual(self.detail(call).json()['status'],'PENDING_APPROVAL')
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.support_token).status_code,409)
        self.assertFalse(process_once());self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],0)

    def test_support_unassigned_and_unaccepted_cannot_submit(self):
        call=self.call();self.accept(call,self.support_token)
        body={'work_performed':'Work','findings':'Found','resolution_status':'COMPLETED','resolution':'Fixed'}
        for token,status in ((self.support_token,403),(self.outsider_token,404),(self.lead_token,409),(self.admin,403)):
            self.assertEqual(self.post('/'+call['id']+'/reports',body,token).status_code,status)

    def test_required_photo_report_gate(self):
        call=self.call(photos_required=True)
        self.assertEqual(self.submit(call).status_code,422)
        self.accept(call);photo=self.photo(call).json()['id']
        self.assertEqual(self.post('/'+call['id']+'/work',{**self.work,'photo_ids':[photo]},self.lead_token).status_code,201)
        self.assertEqual(self.submit(call).status_code,201)

    def test_original_assigner_only_and_pending_bucket(self):
        call,report=self.ready();other=self.create('another@example.test','ADMIN');token=self.login(other['email'],self.password)
        self.assertEqual(self.review(call,report,token=token).status_code,403)
        self.assertEqual(self.review(call,report,token=self.support_token).status_code,403)
        self.assertEqual(len(self.client.get('/api/v1/tasks/pending-approvals',headers=self.headers()).json()),1)
        self.assertEqual(self.client.get('/api/v1/tasks/pending-approvals',headers=self.headers(token)).json(),[])
        self.assertEqual(self.client.get('/api/v1/tasks/pending-approvals',headers=self.headers(self.lead_token)).status_code,403)
        with self.assertRaises(psycopg.Error):self.execute("INSERT INTO report_reviews(report_id,reviewer_id,decision,remarks) VALUES(%s,%s,'APPROVED','')",(report['id'],other['id']))

    def test_rejection_new_version_preserves_old_no_email(self):
        call,report=self.ready()
        self.assertEqual(self.review(call,report,'REJECTED',' ').status_code,422)
        before=self.reports(call).json()[0]['content']
        self.assertEqual(self.review(call,report,'REJECTED','Repeat operational test').status_code,200)
        self.assertEqual(self.detail(call).json()['status'],'REWORK');self.assertFalse(process_once())
        self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],0)
        new=self.submit(call);self.assertEqual(new.status_code,201);self.assertEqual(new.json()['version'],2)
        rows=self.reports(call).json();self.assertEqual(rows[1]['content'],before);self.assertEqual(rows[1]['decision'],'REJECTED')
        self.assertEqual(self.review(call,report).status_code,409)

    def test_approval_locks_call_and_report(self):
        call,report=self.ready();review=self.review(call,report)
        self.assertEqual(review.status_code,200,review.text);self.assertEqual(review.json()['reviewer_id'],str(self.admin_id))
        self.assertIsNotNone(review.json()['reviewed_at']);self.assertEqual(self.detail(call).json()['status'],'CLOSED')
        for sql in ("UPDATE service_reports SET content='{}' WHERE id=%s",'DELETE FROM service_reports WHERE id=%s'):
            with self.assertRaises(psycopg.Error):self.execute(sql,(report['id'],))
        self.assertEqual(self.post('/'+call['id']+'/reports',{'work_performed':'Work','findings':'Found','resolution_status':'COMPLETED','resolution':'Done'},self.lead_token).status_code,409)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.lead_token).status_code,409)
        self.assertEqual(self.review(call,report).status_code,409)
        self.assertEqual(self.job()[0],'QUEUED')

    def test_concurrent_approvals_single_outbox_and_retry(self):
        call,report=self.ready();key=uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows=list(pool.map(lambda _:self.review(call,report,key=key),range(2)))
        self.assertTrue(all(r.status_code==200 for r in rows));self.assertEqual(rows[0].json(),rows[1].json())
        self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],1)
        self.assertEqual(self.execute('SELECT count(*) FROM report_reviews')[0][0],1)

    def test_duplicate_submissions_and_competing_decisions(self):
        call=self.call();self.accept(call);key=uuid4()
        first=self.submit(call,key=key)
        body={'work_performed':'Consolidated service work','findings':'Scanner feed issue confirmed',
              'resolution_status':'COMPLETED','resolution':'Replaced roller and tested','remarks':'Synthetic test data'}
        second=self.post('/'+call['id']+'/reports',body,self.lead_token,key)
        self.assertEqual(first.json(),second.json());self.assertEqual(self.execute('SELECT count(*) FROM service_reports')[0][0],1)
        report=first.json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda decision:self.review(call,report,decision,'Review decision'),['APPROVED','REJECTED']))
        self.assertEqual(sorted(r.status_code for r in results),[200,409])
        self.assertEqual(self.execute('SELECT count(*) FROM report_reviews')[0][0],1)

    def test_reassigned_previous_lead_cannot_submit_final(self):
        call=self.call();self.accept(call)
        self.assertEqual(self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'New lead'}).status_code,200)
        body={'work_performed':'Work','findings':'Found','resolution_status':'COMPLETED','resolution':'Done'}
        self.assertEqual(self.post('/'+call['id']+'/reports',body,self.lead_token).status_code,403)
        self.accept(call,self.outsider_token)
        self.assertEqual(self.post('/'+call['id']+'/reports',body,self.outsider_token).status_code,201)

    def test_pdf_generation_protected_and_test_email(self):
        call,report=self.ready(photos=True)
        url='/api/v1/tasks/'+call['id']+'/reports/'+report['id']+'/pdf'
        self.assertEqual(self.client.get(url,headers=self.headers()).status_code,404)
        self.assertEqual(self.review(call,report).status_code,200)
        with patch.dict(os.environ,{'EMAIL_ADAPTER':'test'}):self.assertTrue(process_once())
        self.assertEqual(self.job(),('TEST_STORED',1,None));self.assertFalse(process_once())
        data=self.client.get(url,headers=self.headers(self.support_token))
        self.assertEqual(data.status_code,200);self.assertEqual(data.headers['content-type'],'application/pdf')
        reader=PdfReader(io.BytesIO(data.content));text='\n'.join(p.extract_text() for p in reader.pages)
        for value in (call['call_number'],'Customer','Replaced roller','Approved by','Consolidated service work'):self.assertIn(value,text)
        self.assertTrue(any(len(p.images)>0 for p in reader.pages))
        self.assertEqual(self.client.get(url,headers=self.headers(self.outsider_token)).status_code,404)
        self.assertEqual(self.client.get(url).status_code,401)
        messages=list(Path(self.temp.name).glob('test-mail/*.eml'));self.assertEqual(len(messages),1)
        self.assertIn(b'application/pdf',messages[0].read_bytes())
        self.assertNotIn('storage_key',self.reports(call).text)
        with self.assertRaises(psycopg.Error):self.execute("UPDATE report_pdfs SET sha256='changed'")

    def test_failure_and_safe_retry_use_same_message_id(self):
        call,report=self.ready();self.review(call,report);calls=[]
        def transient(adapter,message,job):calls.append(message['Message-ID']);raise SafeRetry('Temporary provider failure')
        process_once(transient);self.assertEqual(self.job()[0],'FAILED');self.assertFalse(process_once(transient))
        self.execute("UPDATE delivery_jobs SET next_attempt_at=clock_timestamp()-interval '1 second'")
        def accepted(adapter,message,job):calls.append(message['Message-ID']);return 'SENT','SMTP_ACCEPTED'
        process_once(accepted);self.assertEqual(self.job()[0],'SENT');self.assertEqual(calls[0],calls[1]);self.assertEqual(self.job()[1],2)
        self.assertIsNotNone(self.job()[2]);self.assertFalse(process_once(accepted))

    def test_uncertain_send_and_worker_recovery_never_resend(self):
        call,report=self.ready();self.review(call,report)
        def ambiguous(*args):raise UncertainDelivery('Unknown provider outcome')
        process_once(ambiguous);self.assertEqual(self.job()[0],'UNCERTAIN');self.assertFalse(process_once(ambiguous))
        with self.assertRaises(psycopg.Error):self.execute("UPDATE delivery_jobs SET status='QUEUED'")

    def test_interrupted_sending_is_uncertain(self):
        call,report=self.ready();self.review(call,report)
        job=self.execute("UPDATE delivery_jobs SET status='PROCESSING',attempts=1 RETURNING id")[0][0]
        self.execute("INSERT INTO delivery_attempt_events(job_id,attempt,kind) VALUES(%s,1,'SENDING')",(job,))
        self.assertFalse(process_once());self.assertEqual(self.job()[0],'UNCERTAIN')

    def test_permanent_failure_blocks_retry(self):
        call,report=self.ready();self.review(call,report)
        def denied(*args):raise PermanentFailure('Invalid provider configuration')
        self.assertTrue(process_once(denied));self.assertEqual(self.job()[0],'BLOCKED');self.assertFalse(process_once(denied))

    def test_two_workers_process_only_once(self):
        call,report=self.ready();self.review(call,report)
        with patch.dict(os.environ,{'EMAIL_ADAPTER':'test'}):
            with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:process_once(),range(2)))
        self.assertEqual(self.job()[0],'TEST_STORED');self.assertEqual(self.job()[1],1)
        self.assertEqual(len(list(Path(self.temp.name).glob('test-mail/*.eml'))),1)

    def test_pdf_failure_prevents_email_then_recovers(self):
        call,report=self.ready();self.review(call,report);sent=MagicMock(return_value=('SENT','SMTP_ACCEPTED'))
        with patch('app.delivery.generate_pdf',side_effect=OSError('private path hidden')):process_once(sent)
        sent.assert_not_called();self.assertEqual(self.job()[0],'FAILED')
        self.assertNotIn('private path',self.reports(call).text)
        self.execute("UPDATE delivery_jobs SET next_attempt_at=clock_timestamp()-interval '1 second'")
        process_once(sent);sent.assert_called_once();self.assertEqual(self.job()[0],'SENT')

    def test_smtp_acceptance_transient_and_ambiguous_protocol_results(self):
        from email.message import EmailMessage
        message=EmailMessage();message['From']='service@example.test';message['To']='customer@example.test';message.set_content('Synthetic')
        env={'SMTP_HOST':'smtp.example.test','SMTP_FROM':'service@example.test','SMTP_SECURITY':'starttls','SMTP_USERNAME':''}
        with patch.dict(os.environ,env),patch('app.delivery.smtplib.SMTP') as provider:
            provider.return_value.send_message.return_value={}
            self.assertEqual(smtp_send(message,'customer@example.test')[0],'SENT')
            provider.return_value.send_message.side_effect=smtplib.SMTPDataError(451,b'Temporary')
            with self.assertRaises(SafeRetry):smtp_send(message,'customer@example.test')
            provider.return_value.send_message.side_effect=smtplib.SMTPServerDisconnected('lost response')
            with self.assertRaises(UncertainDelivery):smtp_send(message,'customer@example.test')

    def test_upgrade_from_phase4_preserves_history(self):
        schema='reportupgrade_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as conn:
            for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('00[1-5]_*.sql')):
                conn.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            self.assertEqual(conn.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],5)
            employee=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Legacy','legacy@example.test','preserved','ADMIN') RETURNING id").fetchone()[0]
            call=conn.execute("""INSERT INTO service_calls(original_assigner_id,hospital_site,customer_name,customer_email,issue,priority,assignment_date,photos_required,workflow_version)
              VALUES(%s,'Old site','Old customer','old@example.test','Issue','NORMAL',current_date,false,0) RETURNING id,call_number,created_at""",(employee,)).fetchone()
            engineer=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Old lead','oldlead@example.test','preserved','EMPLOYEE') RETURNING id").fetchone()[0]
            assignment=conn.execute("INSERT INTO assignments(call_id,engineer_id,responsibility) VALUES(%s,%s,'LEAD') RETURNING id",(call[0],engineer)).fetchone()[0]
            report=conn.execute("INSERT INTO service_reports(call_id,lead_assignment_id,version,content) VALUES(%s,%s,1,'{\"legacy\":true}') RETURNING id,submitted_at",(call[0],assignment)).fetchone()
            review=conn.execute("INSERT INTO report_reviews(report_id,reviewer_id,decision,remarks) VALUES(%s,%s,'APPROVED','Retained approval') RETURNING id,reviewed_at",(report[0],employee)).fetchone()
            job=conn.execute("INSERT INTO delivery_jobs(review_id,status,sent_at) VALUES(%s,'SENT',now()) RETURNING id,sent_at",(review[0],)).fetchone()
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as conn:
            self.assertEqual(conn.execute('SELECT id,call_number,created_at FROM service_calls').fetchone(),call)
            self.assertEqual(conn.execute('SELECT name,password_hash FROM employees WHERE id=%s',(employee,)).fetchone(),('Legacy','preserved'))
            self.assertEqual(conn.execute('SELECT id,submitted_at FROM service_reports').fetchone(),report)
            self.assertEqual(conn.execute('SELECT workflow_version,content FROM service_reports').fetchone(),(0,{'legacy':True}))
            self.assertEqual(conn.execute('SELECT id,reviewed_at FROM report_reviews').fetchone(),review)
            self.assertEqual(conn.execute('SELECT id,sent_at FROM delivery_jobs').fetchone(),job)
            self.assertEqual(conn.execute('SELECT managed_version,status FROM delivery_jobs').fetchone(),(0,'SENT'))
            self.assertEqual(conn.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],27)
        with patch.dict(os.environ,{'DATABASE_URL':url}):self.assertFalse(process_once())
