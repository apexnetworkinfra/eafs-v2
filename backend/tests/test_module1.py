"""Module 1: real PostgreSQL branch isolation, role and legacy migration checks."""
import io,os,tempfile,unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from pypdf import PdfReader
from app.migrate import migrate
from app.security import verify
import test_identity as fixtures
import test_attendance as attendance

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module1Tests(unittest.TestCase):
    execute=fixtures.IdentityTests.execute;login=fixtures.IdentityTests.login;headers=fixtures.IdentityTests.headers
    branch=fixtures.IdentityTests.branch;create=fixtures.IdentityTests.create;update=fixtures.IdentityTests.update
    photo=attendance.AttendanceTests.photo;punch=attendance.AttendanceTests.punch;post=attendance.AttendanceTests.post
    def setUp(self):
        fixtures.IdentityTests.setUp(self)
        self.a=self.branch('Synthetic North');self.b=self.branch('Synthetic South')
        self.person=self.create('north@example.test',branch_id=self.a);self.other=self.create('south@example.test',branch_id=self.b)
        self.hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a)
        self.token=self.login(self.person['email'],self.password);self.hr_token=self.login(self.hr['email'],self.password)
        self.other_token=self.login(self.other['email'],self.password)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ,{'ATTENDANCE_MEDIA_ROOT':self.temp.name});env.start();self.addCleanup(env.stop)
        self.loc={'latitude':12.5,'longitude':77.5,'accuracy_m':10,'age_ms':1000,'precision':'PRECISE'}
    def get(self,path,token=None,**params):return self.client.get('/api/v1'+path,headers=self.headers(token),params=params)
    def management_body(self,**changes):return {'name':'Synthetic Account','email':'new@example.test','role':'EMPLOYEE','branch_id':self.a,'password':self.password,**changes}
    def report(self,token):
        response=self.client.post('/api/v1/direct-service-reports',headers={**self.headers(token),'Idempotency-Key':str(uuid4())},json={'customer_site':'Synthetic Site','service_address':'Test address','work_description':'Synthetic isolated work'})
        self.assertEqual(response.status_code,201,response.text);return response.json()
    def call(self,employee,token=None):
        response=self.client.post('/api/v1/tasks',headers={**self.headers(token),'Idempotency-Key':str(uuid4())},json={'hospital_site':'Synthetic Site','customer_name':'Synthetic Customer','customer_email':'customer@example.test','issue':'Test work','priority':'NORMAL','assignment_date':'2026-10-23','photos_required':False,'lead_engineer':employee['id']})
        self.assertEqual(response.status_code,201,response.text);return response.json()
    def test_manager_all_branches_and_server_filter_pagination(self):
        self.assertEqual(len(self.get('/branches').json()),2)
        rows=self.get('/employees',branch_id=self.b,limit=1).json();self.assertEqual([r['id'] for r in rows],[self.other['id']])
        self.assertEqual(self.get('/employees',branch_id=self.b,offset=1).json(),[])
        self.assertEqual(self.get('/employees/'+self.other['id']).status_code,200)
        self.assertEqual(self.get('/auth/me').json()['role'],'MANAGER')
    def test_hr_directory_filters_search_and_forged_ids(self):
        rows=self.get('/employees',self.hr_token).json();self.assertEqual({r['id'] for r in rows},{self.hr['id'],self.person['id']})
        self.assertEqual(self.get('/employees',self.hr_token,q='south').json(),[])
        self.assertEqual(self.get('/employees',self.hr_token,branch_id=self.b).status_code,403)
        self.assertEqual(self.get('/employees/'+self.other['id'],self.hr_token).status_code,404)
        self.assertEqual([b['id'] for b in self.get('/branches',self.hr_token).json()],[self.a])
        self.assertEqual(self.get('/branches/legacy-review',self.hr_token).status_code,403)
    def test_manager_only_branch_mutations_and_inactive_safety(self):
        for token in (self.hr_token,self.token):
            self.assertEqual(self.client.post('/api/v1/branches',headers=self.headers(token),json={'name':'Denied'}).status_code,403)
            self.assertEqual(self.client.put('/api/v1/branches/'+self.a,headers=self.headers(token),json={'name':'Denied'}).status_code,403)
        self.assertEqual(self.client.put('/api/v1/branches/'+self.a,headers=self.headers(),json={'name':'Synthetic North','active':False}).status_code,409)
        empty=self.branch('Empty branch')
        self.assertEqual(self.client.put('/api/v1/branches/'+empty,headers=self.headers(),json={'name':'Empty renamed','address':'Test address','active':False}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/employees',headers=self.headers(),json=self.management_body(branch_id=empty)).status_code,422)
        self.assertEqual(self.client.post('/api/v1/branches',headers=self.headers(),json={'name':' synthetic north '}).status_code,409)
        self.assertEqual(len(self.get('/branches',active_only=True).json()),2)
    def test_hr_account_management_restrictions(self):
        path='/api/v1/employees'
        self.assertEqual(self.client.post(path,headers=self.headers(self.hr_token),json=self.management_body()).status_code,201)
        for changes in ({'role':'LOCATION_ADMIN'},{'role':'MANAGER'},{'branch_id':self.b}):
            self.assertIn(self.client.post(path,headers=self.headers(self.hr_token),json=self.management_body(**changes)).status_code,(403,409))
        for person in (self.hr,self.other):
            body={k:person[k] for k in ('name','email','role','active','branch_id')}
            self.assertIn(self.client.put(path+'/'+person['id'],headers=self.headers(self.hr_token),json=body).status_code,(403,404))
        self.assertEqual(self.update(self.person,branch_id=self.b).status_code,409)
        self.assertEqual(self.client.post(path,headers=self.headers(),json=self.management_body(role='LOCATION_ADMIN')).status_code,409)
        self.assertEqual(self.client.post(path,headers=self.headers(),json=self.management_body(role='MANAGER')).status_code,409)
    def test_employee_private_and_admin_endpoints(self):
        for path in ('/employees','/admin/dashboard/filters','/admin/dashboard/attendance','/admin/dashboard/tasks','/tasks/engineers','/direct-service-reports/summary','/branches/legacy-review','/attendance/admin/records'):
            self.assertEqual(self.get(path,self.token).status_code,403,path)
        self.assertEqual(self.get('/employees/'+self.other['id'],self.token).status_code,403)
        self.assertEqual(self.get('/employees/'+self.person['id'],self.token).status_code,200)
        self.assertEqual(self.client.post('/api/v1/employees',headers=self.headers(self.token),json=self.management_body()).status_code,403)
    def test_hr_password_reset_and_deactivation_revoke_sessions(self):
        replacement=self.password+'x'
        self.assertEqual(self.update(self.hr,password=replacement).status_code,200)
        self.assertEqual(self.get('/auth/me',self.hr_token).status_code,401)
        self.hr_token=self.login(self.hr['email'],replacement)
        self.assertEqual(self.update(self.hr,active=False).status_code,200)
        self.assertEqual(self.get('/auth/me',self.hr_token).status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'identifier':self.hr['email'],'password':replacement}).status_code,401)
        self.assertEqual(self.execute('SELECT count(*) FROM employees WHERE id=%s',(self.hr['id'],))[0][0],1)
    def test_employee_id_login_and_legacy_email_compatibility(self):
        self.assertIsNone(self.person['employee_code'])
        self.execute('UPDATE employees SET employee_code=%s WHERE id=%s',('EMP-0001',self.person['id']))
        response=self.client.post('/api/v1/auth/login',json={'identifier':'emp-0001','password':self.password})
        self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['employee']['employee_code'],'EMP-0001')
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'email':self.person['email'],'password':self.password}).status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'identifier':self.other['email'],'password':self.password}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'identifier':'hr@example.test','password':self.password}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/employees',headers=self.headers(),json=self.management_body(employee_code='FORGED-ID')).status_code,422)
    def test_hr_attendance_private_photo_events_and_direct_punch_out(self):
        row=self.punch()
        self.assertEqual(self.get('/attendance/admin/records',self.hr_token).json()[0]['id'],row['id'])
        outsider=self.create('hr-south@example.test','LOCATION_ADMIN',branch_id=self.b);token=self.login(outsider['email'],self.password)
        for suffix in ('','/events','/selfie','/duty-report'):
            self.assertEqual(self.get('/attendance/'+row['id']+suffix,token).status_code,404,suffix)
        self.assertEqual(self.get('/attendance/admin/records',token,employee_id=self.person['id']).status_code,404)
        self.assertEqual(self.get('/attendance/'+row['id']+'/selfie',self.hr_token).status_code,200)
        result=self.post('/'+row['id']+'/punch-out',{'location':self.loc});self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['state'],'CLOSED');self.assertIsNotNone(result.json()['working_duration_seconds'])
        self.assertEqual(self.get('/attendance/admin/records',self.hr_token,state='CLOSED').json()[0]['id'],row['id'])
        self.assertEqual(self.execute('SELECT branch_id FROM attendance WHERE id=%s',(row['id'],))[0][0],__import__('uuid').UUID(self.a))
    def test_direct_report_scope_detail_summary_pdf(self):
        north=self.report(self.token);south=self.report(self.other_token)
        self.assertEqual([r['id'] for r in self.get('/direct-service-reports',self.hr_token).json()['records']],[north['id']])
        self.assertEqual(self.get('/direct-service-reports/summary',self.hr_token).json()['total'],1)
        for path in ('/direct-service-reports/'+south['id'],'/direct-service-reports/employees/'+self.other['id']+'/pdf','/employees/'+self.other['id']+'/service-summary.pdf'):
            self.assertEqual(self.get(path,self.hr_token).status_code,404,path)
        self.assertEqual(self.get('/direct-service-reports',self.hr_token,employee_id=self.other['id']).status_code,404)
        self.assertEqual(self.get('/direct-service-reports',self.hr_token,q='south').json()['records'],[])
        response=self.get('/direct-service-reports/employees/'+self.person['id']+'/pdf',self.hr_token)
        self.assertEqual(response.status_code,200);self.assertIn('Synthetic isolated work',PdfReader(io.BytesIO(response.content)).pages[0].extract_text())
        self.assertEqual(len(self.get('/direct-service-reports').json()['records']),2)
    def test_task_branch_isolation_and_employee_assignment_bucket(self):
        north=self.call(self.person,self.hr_token);south=self.call(self.other)
        self.assertEqual([r['id'] for r in self.get('/tasks',self.hr_token).json()],[north['id']])
        self.assertEqual([r['id'] for r in self.get('/tasks',self.token).json()],[north['id']])
        self.assertEqual(self.get('/tasks/'+south['id'],self.hr_token).status_code,404)
        self.assertEqual(self.get('/tasks',self.hr_token,employee_id=self.other['id']).status_code,404)
        self.assertEqual(self.get('/tasks/'+south['id']+'/reports',self.hr_token).status_code,404)
        self.assertEqual({e['id'] for e in self.get('/tasks/engineers',self.hr_token).json()},{self.person['id']})
        response=self.client.post('/api/v1/tasks/'+south['id']+'/reassign',headers={**self.headers(self.hr_token),'Idempotency-Key':str(uuid4())},json={'lead_engineer':self.person['id'],'reason':'Forged'})
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.get('/tasks/'+south['id'],self.token).status_code,404)
        self.assertEqual(len(self.get('/tasks').json()),2)
        for suffix in ('/photos/'+str(uuid4()),'/reports/'+str(uuid4())+'/pdf'):
            self.assertEqual(self.get('/tasks/'+south['id']+suffix,self.hr_token).status_code,404)
        # Old calls have null snapshot branch: reassignment must still respect reviewed history.
        self.execute('UPDATE service_calls SET branch_id=NULL WHERE id=%s',(north['id'],))
        rejected=self.client.post('/api/v1/tasks/'+north['id']+'/reassign',headers={**self.headers(self.hr_token),'Idempotency-Key':str(uuid4())},json={'lead_engineer':self.other['id'],'reason':'Cross-branch legacy forgery'})
        self.assertEqual(rejected.status_code,422,rejected.text)
        self.assertEqual(self.execute('SELECT count(*) FROM assignments WHERE call_id=%s AND ended_at IS NULL',(north['id'],))[0][0],1)
        base='/api/v1/tasks/'+north['id']
        def command(path,body,token):return self.client.post(base+path,headers={**self.headers(token),'Idempotency-Key':str(uuid4())},json=body)
        self.assertEqual(command('/accept',{},self.token).status_code,200)
        report=command('/reports',{'work_performed':'Synthetic work','findings':'Test findings','resolution_status':'COMPLETED','resolution':'Resolved'},self.token)
        self.assertEqual(report.status_code,201,report.text)
        review='/reports/'+report.json()['id']+'/review'
        self.assertEqual(command(review,{'decision':'APPROVED'},self.admin).status_code,403)
        self.assertEqual(command(review,{'decision':'APPROVED'},self.hr_token).status_code,200)
        self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],1) # Queued only; never sent.

    def test_hr_dashboard_aggregates_and_filters_are_scoped(self):
        self.call(self.person);self.call(self.other)
        self.assertEqual(self.get('/admin/dashboard/attendance',self.hr_token).json()['kpis']['total_employees'],1)
        self.assertEqual(self.get('/admin/dashboard/attendance',self.hr_token,branch='Synthetic South').json()['kpis']['total_employees'],0)
        self.assertEqual(self.get('/admin/dashboard/tasks',self.hr_token).json()['kpis']['total'],1)
        branches=self.get('/admin/dashboard/filters',self.hr_token).json()['branches'];self.assertNotIn('Synthetic South',branches)
        self.assertEqual(self.get('/admin/dashboard/tasks').json()['kpis']['total'],2)
    def test_legacy_unmapped_accounts_stay_private_until_manager_review(self):
        self.execute('UPDATE employees SET branch_id=NULL,home_branch=%s WHERE id=%s',(' Legacy ambiguous ',self.other['id']))
        self.assertEqual(self.get('/auth/me',self.other_token).status_code,200)
        self.assertTrue(self.get('/auth/me',self.other_token).json()['branch_review_required'])
        self.assertEqual(self.get('/employees/'+self.other['id'],self.hr_token).status_code,404)
        self.assertEqual(self.get('/employees/'+self.other['id']).status_code,200)
        self.assertEqual(self.update({**self.other,'branch_id':None},branch_id=self.b).status_code,200)
    def test_legacy_migration_preserves_names_and_blocks_multiple_admins(self):
        for multiple in (False,True):
            schema='module1upgrade_'+uuid4().hex
            with psycopg.connect(self.base,autocommit=True) as c:c.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
            url=make_conninfo(self.base,options=f'-c search_path={schema}')
            with psycopg.connect(url) as c:
                for path in sorted((Path(__file__).parents[1]/'migrations').glob('*.sql')):
                    if int(path.name.split('_')[0])<=9:c.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
                c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Legacy Manager','manager@legacy.test','preserved','ADMIN')")
                if multiple:c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Second Admin','second@legacy.test','preserved','ADMIN')")
                for index,name in enumerate(('North',' north ',None)):
                    c.execute("INSERT INTO employees(name,email,password_hash,role,home_branch) VALUES('Legacy',%s,'preserved','EMPLOYEE',%s)",(f'legacy{index}@example.test',name))
            with patch.dict(os.environ,{'DATABASE_URL':url}):
                if multiple:
                    with self.assertRaises(psycopg.Error):migrate()
                else:migrate();migrate()
            with psycopg.connect(url) as c:
                self.assertEqual(c.execute('SELECT count(*) FROM employees').fetchone()[0],5 if multiple else 4)
                self.assertEqual(c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],9 if multiple else 17)
                if multiple:self.assertEqual(c.execute("SELECT count(*) FROM employees WHERE role='ADMIN'").fetchone()[0],2)
                else:
                    self.assertEqual(c.execute('SELECT count(*) FROM branches').fetchone()[0],0)
                    self.assertEqual(c.execute('SELECT count(*) FROM employees WHERE branch_id IS NOT NULL OR employee_code IS NOT NULL').fetchone()[0],0)
                    self.assertEqual(c.execute("SELECT count(*) FROM legacy_branch_review WHERE reason='AMBIGUOUS_NORMALIZED_NAMES'").fetchone()[0],2)
                    self.assertEqual(c.execute("SELECT count(*) FROM legacy_branch_review WHERE reason='MISSING'").fetchone()[0],1)
                    self.assertEqual({r[0] for r in c.execute('SELECT home_branch FROM employees WHERE home_branch IS NOT NULL')},{'North',' north '})
