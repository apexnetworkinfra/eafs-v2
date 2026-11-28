import io,os,unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
from unittest.mock import patch
from pathlib import Path
from pypdf import PdfReader
import psycopg
import test_tasks as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class DirectReportTests(unittest.TestCase):
    execute=fixtures.TaskTests.execute;login=fixtures.TaskTests.login;headers=fixtures.TaskTests.headers
    create=fixtures.TaskTests.create;update=fixtures.TaskTests.update
    branch=__import__('test_identity').IdentityTests.branch

    def setUp(self):
        fixtures.TaskTests.setUp(self)
        self.body={'customer_site':'SYNTHETIC North Hospital','service_address':'Synthetic address, Test City','work_description':'Synthetic scanner feed maintenance'}
        self.today=str(datetime.now(ZoneInfo('Asia/Kolkata')).date())
    def submit(self,token=None,body=None,key=None):
        return self.client.post('/api/v1/direct-service-reports',json=body or self.body,headers={**self.headers(token or self.lead_token),'Idempotency-Key':str(key or uuid4())})
    def listing(self,token=None,**params):return self.client.get('/api/v1/direct-service-reports',headers=self.headers(token),params=params)
    def pdf(self,employee=None,token=None,**params):return self.client.get('/api/v1/direct-service-reports/employees/'+(employee or self.lead)['id']+'/pdf',headers=self.headers(token),params=params)

    def test_direct_submission_without_tasks_server_identity_time(self):
        response=self.submit();self.assertEqual(response.status_code,201,response.text)
        report=response.json();self.assertEqual(report['employee_id'],self.lead['id']);self.assertEqual(report['employee_name'],self.lead['name']);self.assertEqual(report['service_date'],self.today)
        self.assertTrue(report['submitted_at']);self.assertEqual(self.execute('SELECT count(*) FROM service_calls')[0][0],0)
        self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],0)
        self.assertEqual(self.listing().json()['records'][0]['id'],report['id'])
        self.assertEqual(self.execute("SELECT count(*) FROM audit_events WHERE action='DIRECT_SERVICE_REPORT_SUBMITTED'")[0][0],1)

    def test_identity_and_time_spoofing_and_required_fields_rejected(self):
        for field,value in [('employee_id',self.support['id']),('employee_name','Spoof'),('service_date','2000-01-01'),('submitted_at','2000-01-01T00:00:00Z')]:
            self.assertEqual(self.submit(body={**self.body,field:value}).status_code,422)
        for field in self.body:
            self.assertEqual(self.submit(body={**self.body,field:' '}).status_code,422)
            missing={k:v for k,v in self.body.items() if k!=field};self.assertEqual(self.submit(body=missing).status_code,422)
        self.assertEqual(self.submit(body={**self.body,'work_description':'x'*8001}).status_code,422)

    def test_employee_own_records_admin_all_and_no_public_access(self):
        first=self.submit().json();self.submit(self.support_token)
        own=self.listing(self.lead_token).json()['records'];self.assertEqual(len(own),1);self.assertEqual(own[0]['id'],first['id'])
        self.assertEqual(len(self.listing().json()['records']),2)
        self.assertEqual(self.listing(self.lead_token,employee_id=self.support['id']).status_code,403)
        url='/api/v1/direct-service-reports/'+first['id']
        self.assertEqual(self.client.get(url,headers=self.headers(self.support_token)).status_code,404)
        self.assertEqual(self.client.get(url,headers=self.headers()).status_code,200)
        self.assertEqual(self.client.get('/api/v1/direct-service-reports').status_code,401)
        self.assertEqual(self.submit(self.admin).status_code,403)
        self.assertEqual(self.client.get('/api/v1/direct-service-reports/summary',headers=self.headers(self.lead_token)).status_code,403)

    def test_idempotent_retry_and_conflicting_payload(self):
        key=uuid4();first=self.submit(key=key);again=self.submit(key=key)
        self.assertEqual(again.status_code,200);self.assertEqual(again.json()['id'],first.json()['id'])
        self.assertEqual(self.submit(key=key,body={**self.body,'work_description':'Different'}).status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM direct_service_reports')[0][0],1)

    def test_search_date_grouping_and_pagination(self):
        self.submit();self.submit(self.support_token,body={**self.body,'customer_site':'SYNTHETIC West Clinic'})
        self.assertEqual(len(self.listing(q='West').json()['records']),1)
        self.assertEqual(self.listing(q='%').json()['records'],[])
        self.assertEqual(len(self.listing(q=self.lead['name']).json()['records']),2)
        first=self.listing(limit=1,grouped=True).json();second=self.listing(limit=1,offset=1,grouped=True).json()
        self.assertTrue(first['has_more']);self.assertNotEqual(first['records'][0]['id'],second['records'][0]['id'])
        self.assertFalse(second['has_more']);self.assertEqual(len(self.listing(start=self.today,end=self.today).json()['records']),2)
        self.assertEqual(self.listing(end='2000-01-01').json()['records'],[])
        self.assertEqual(self.listing(start='2026-10-23',end='2026-10-01').status_code,422)
        self.assertEqual(self.client.get('/api/v1/direct-service-reports/summary',headers=self.headers()).json()['total'],2)

    def test_employee_pdf_content_filter_privacy_and_failure(self):
        self.submit(body={**self.body,'work_description':'Synthetic own work. '+('Verified maintenance. '*240)})
        self.submit(self.support_token,body={**self.body,'work_description':'OTHER EMPLOYEE CONFIDENTIAL WORK'})
        response=self.pdf(start=self.today,end=self.today);self.assertEqual(response.status_code,200)
        reader=PdfReader(io.BytesIO(response.content));text='\n'.join(p.extract_text() for p in reader.pages)
        for expected in ('Employee Service Reports',self.lead['id'],self.today,'SYNTHETIC North Hospital','Synthetic address','Synthetic own work','Page 1'):self.assertIn(expected,text)
        self.assertNotIn('OTHER EMPLOYEE CONFIDENTIAL WORK',text)
        self.assertEqual(self.pdf(token=self.lead_token).status_code,403)
        self.assertEqual(self.pdf(employee={'id':str(uuid4())}).status_code,404)
        self.assertEqual(response.headers['cache-control'],'no-store')
        if os.environ.get('EAFS_DIRECT_SAMPLE'):Path(os.environ['EAFS_DIRECT_SAMPLE']).write_bytes(response.content)
        empty=PdfReader(io.BytesIO(self.pdf(q='Not present').content));self.assertIn('No direct service reports',empty.pages[0].extract_text())
        with patch('app.report_pdf.generate_direct_summary',side_effect=OSError('private-path-secret')):
            failed=self.pdf();self.assertEqual(failed.status_code,503);self.assertNotIn('private-path-secret',failed.text)

    def test_inactive_sessions_and_immutable_history(self):
        report=self.submit().json()
        with self.assertRaises(psycopg.Error):self.execute('UPDATE direct_service_reports SET work_description=\'Changed\' WHERE id=%s',(report['id'],))
        self.update(self.lead,active=False)
        self.assertEqual(self.submit().status_code,401);self.assertEqual(self.listing(self.lead_token).status_code,401)
        self.assertEqual(len(self.listing(employee_id=self.lead['id']).json()['records']),1)

    def test_upgrade_eight_preserves_legacy_and_repeat_migrations(self):
        from app.migrate import migrate
        from psycopg.conninfo import make_conninfo
        schema='directupgrade_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as c:c.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as c:
            for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('00[1-7]_*.sql')):c.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            person=c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Synthetic Retained Admin','retained@example.test','preserved','ADMIN') RETURNING id,created_at").fetchone()
            call=c.execute("INSERT INTO service_calls(original_assigner_id,hospital_site,customer_name,customer_email,issue,priority,assignment_date,photos_required) VALUES(%s,'Synthetic Site','Synthetic Customer','customer@example.test','Historical work','NORMAL',current_date,false) RETURNING id,call_number,created_at",(person[0],)).fetchone()
            engineer=c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Synthetic Retained Engineer','engineer@example.test','preserved','EMPLOYEE') RETURNING id").fetchone()[0]
            c.execute("INSERT INTO assignments(call_id,engineer_id,responsibility) VALUES(%s,%s,'LEAD')",(call[0],engineer))
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as c:
            self.assertEqual(c.execute('SELECT id,created_at FROM employees WHERE id=%s',(person[0],)).fetchone(),person)
            self.assertEqual(c.execute('SELECT id,call_number,created_at FROM service_calls').fetchone(),call)
            self.assertEqual(c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],24)
