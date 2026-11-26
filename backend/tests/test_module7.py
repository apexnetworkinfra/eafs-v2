"""Module 7 real PostgreSQL tests, random isolated schemas only."""
import os,unittest,io,json,base64,secrets,zipfile
from datetime import timedelta
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pypdf import PdfReader
import test_attendance as f
@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module7Tests(unittest.TestCase):
 setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
 create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
 post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch
 def call(self,path='',body=None,token=None,method='GET',key=None,**params):return self.client.request(method,'/api/v1/service-reports'+path,headers={**self.headers(token),'Idempotency-Key':str(key or uuid4())},json=body,params=params)
 def submit(self,token=None,key=None,**changes):
  body=dict(issue='Scanner issue',resolution='Cleaned and tested',next_visit='',resolution_status='RESOLVED');body.update(changes);return self.call(body=body,token=token or self.token,method='POST',key=key)
 def report(self,**changes):
  r=self.submit(**changes);self.assertEqual(r.status_code,201,r.text);return r.json()
 def text(self,response):
  self.assertEqual(response.status_code,200,response.text[:100] if response.headers.get('content-type')!='application/pdf' else 'PDF');return '\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)
 def contact(self):
  env=patch.dict(os.environ,{'JOINING_DATA_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()});env.start();self.addCleanup(env.stop)
  from app.joining import encrypt
  id=uuid4();data=json.dumps({'mobile':'9876543210','pan':'ABCDE1234F','aadhaar':'234567891234','daily_rate':'PRIVATE_SALARY'}).encode()
  self.execute("UPDATE employees SET employee_code='EMPM7001' WHERE id=%s",(self.person['id'],))
  self.execute("INSERT INTO joining_records(id,employee_id,branch_id,status,name,email,encrypted_profile,created_by) VALUES(%s,%s,%s,'COMPLETE','Employee',%s,%s,%s)",(id,self.person['id'],self.person['branch_id'],self.person['email'],encrypt(data,id),self.admin_id))
 def test_identity_profile_snapshots_and_private_fields(self):
  self.contact();profile=self.call('/me/profile',token=self.token).json();self.assertEqual(profile['mobile'],'9876543210');self.assertEqual(profile['employee_code'],'EMPM7001');self.assertNotIn('pan',profile)
  row=self.report();self.assertEqual(row['email'],self.person['email']);self.assertEqual(row['employee_code'],'EMPM7001');self.assertEqual(row['mobile'],'9876543210');self.assertNotIn('pan',row);self.assertNotIn('daily_rate',row)
  self.assertEqual(self.submit(employee_name='Spoofed').status_code,422)
 def test_required_fields_two_states_and_optional_free_text(self):
  for values in [dict(issue=' '),dict(resolution=' '),dict(resolution_status='PENDING'),dict(resolution_status=None)]:self.assertEqual(self.submit(**values).status_code,422)
  row=self.report(resolution_status='NOT_RESOLVED',next_visit='After spare part arrives, not a date');self.assertEqual(row['next_visit'],'After spare part arrives, not a date');self.assertEqual(row['resolution_status'],'NOT_RESOLVED');self.assertEqual(self.report()['next_visit'],'')
 def test_no_attendance_or_assignment_dependency(self):
  self.report();self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],0)
  captured=self.punch();self.report();r=self.post('/'+captured['id']+'/punch-out',{'location':self.loc});self.assertEqual(r.status_code,200,r.text);self.report()
  self.assertEqual(self.execute('SELECT count(*) FROM simple_service_reports')[0][0],3);self.assertEqual(self.execute('SELECT count(*) FROM duty_reports')[0][0],0);self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],0)
 def test_employee_own_only_and_admin_submit_denied(self):
  row=self.report();other=self.create('other@test.example');token=self.login(other['email'],self.password)
  self.assertEqual(self.call('/'+row['id'],token=token).status_code,404);self.assertEqual(self.call('/'+row['id']+'/pdf',token=token).status_code,404)
  self.assertEqual(self.call(token=token,employee_id=self.person['id']).status_code,403);self.assertEqual(self.call(token=token).json()['records'],[]);self.assertEqual(self.submit(token=self.admin).status_code,403)
 def test_hr_branch_scope_all_downloads_and_manager(self):
  row=self.report();hr=self.create('hr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);own=self.login(hr['email'],self.password)
  other=self.create('otherhr@test.example',role='LOCATION_ADMIN');foreign=self.login(other['email'],self.password)
  self.assertEqual(self.call(token=own).json()['summary']['total'],1);self.assertEqual(self.call().json()['summary']['total'],1)
  for path in ['/'+row['id'],'/'+row['id']+'/pdf','/employees/'+self.person['id']+'/pdf','/export.zip']:self.assertEqual(self.call(path,token=foreign).status_code,404,path)
  self.assertEqual(self.call(token=foreign,branch_id=self.person['branch_id']).status_code,403)
 def test_historical_branch_name_identity_preserved(self):
  row=self.report();hr=self.create('oldhr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);old=self.login(hr['email'],self.password);other=self.branch('Other branch')
  self.execute("UPDATE employees SET branch_id=%s,name='Renamed employee' WHERE id=%s",(other,self.person['id']))
  self.execute("UPDATE branches SET name='Renamed branch' WHERE id=%s",(self.person['branch_id'],))
  data=self.call('/'+row['id'],token=old).json()['report'];self.assertEqual(data['branch_id'],row['branch_id']);self.assertEqual(data['branch_name'],row['branch_name']);self.assertEqual(data['employee_name'],row['employee_name'])
  self.assertEqual(self.call('/employees/'+self.person['id']+'/pdf',token=old).status_code,200)
 def test_individual_pdf_content_and_no_sensitive_documents(self):
  self.contact();row=self.report(resolution_status='NOT_RESOLVED',next_visit='Return when approved by site');r=self.call('/'+row['id']+'/pdf',token=self.token);text=self.text(r)
  for expected in [row['reference'],'EMPM7001','9876543210',self.person['email'],'Scanner issue','Cleaned and tested','Next Visit','Not Resolved','Page 1']:self.assertIn(expected,text)
  for private in ['ABCDE1234F','234567891234','PRIVATE_SALARY']:self.assertNotIn(private,text)
  self.assertIn('no-store',r.headers['cache-control']);self.assertEqual(r.headers['content-type'],'application/pdf')
 def test_employee_summary_counts_chronology_and_scope(self):
  a=self.report();b=self.report(resolution_status='NOT_RESOLVED',issue='Second issue');r=self.call('/employees/'+self.person['id']+'/pdf');text=self.text(r)
  self.assertIn('Employee Service Summary',text);self.assertIn('Total reports: 2',text);self.assertLess(text.index(a['reference']),text.index(b['reference']))
  self.assertEqual(self.call('/employees/'+self.person['id']+'/pdf',token=self.token).status_code,403)
 def test_bulk_separate_pdfs_and_manifest(self):
  self.contact();first=self.report();other=self.create('second@test.example');self.execute("UPDATE employees SET employee_code='EMPM7002',name='Second engineer' WHERE id=%s",(other['id'],));token=self.login('EMPM7002',self.password);self.report(token=token,issue='Engineer two issue')
  r=self.call('/export.zip');self.assertEqual(r.status_code,200,r.text[:100]);archive=zipfile.ZipFile(io.BytesIO(r.content));names=archive.namelist();pdfs=[n for n in names if n.endswith('.pdf')];self.assertEqual(len(pdfs),2);self.assertIn('manifest.json',names)
  for name in pdfs:self.assertNotIn('/',name);self.assertNotIn('..',name)
  one=next(n for n in pdfs if n.startswith('EMPM7001'));text=''.join(p.extract_text() for p in PdfReader(io.BytesIO(archive.read(one))).pages);self.assertIn(first['reference'],text);self.assertNotIn('Engineer two issue',text)
  self.assertEqual(self.call('/export.zip',token=self.token).status_code,403)
 def test_bulk_hr_excludes_other_branch(self):
  self.report();hr=self.create('hr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);token=self.login(hr['email'],self.password)
  other=self.create('foreign@test.example',branch_id=self.branch('Foreign branch'));self.report(token=self.login(other['email'],self.password),issue='Foreign report')
  r=self.call('/export.zip',token=token);self.assertEqual(r.status_code,200);archive=zipfile.ZipFile(io.BytesIO(r.content));self.assertEqual(len([n for n in archive.namelist() if n.endswith('.pdf')]),1)
 def test_idempotent_duplicate_and_conflicting_body(self):
  key=uuid4();a=self.submit(key=key);b=self.submit(key=key);self.assertEqual(a.status_code,201);self.assertEqual(b.status_code,200);self.assertEqual(a.json(),b.json());self.assertEqual(self.submit(key=key,issue='Changed issue').status_code,409)
  self.assertEqual(self.execute('SELECT count(*) FROM simple_service_reports')[0][0],1)
 def test_concurrent_submission_same_key(self):
  key=uuid4()
  with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:self.submit(key=key),range(2)))
  self.assertEqual(sorted(x.status_code for x in results),[200,201]);self.assertEqual(self.execute('SELECT count(*) FROM simple_service_report_events')[0][0],1)
 def test_filters_stats_pagination_legacy_separate(self):
  self.report();self.report(issue='Repair needed',resolution_status='NOT_RESOLVED');r=self.call(status='NOT_RESOLVED',q='Repair').json();self.assertEqual(r['summary']['total'],1);self.assertEqual(r['summary']['not_resolved'],1)
  a=self.call(limit=1).json();b=self.call(limit=1,offset=1).json();self.assertTrue(a['has_more']);self.assertNotEqual(a['records'][0]['id'],b['records'][0]['id']);self.assertEqual(self.execute('SELECT count(*) FROM direct_service_reports')[0][0],0)
  self.assertEqual(self.call(start='2026-10-10',end='2026-10-01').status_code,422)
 def test_immutable_reports_and_audit(self):
  self.report();import psycopg
  for table in ['simple_service_reports','simple_service_report_events']:
   with self.assertRaises(psycopg.errors.RaiseException):self.execute('DELETE FROM '+table)
  with self.assertRaises(psycopg.errors.RaiseException):self.execute("UPDATE simple_service_reports SET issue='Overwrite'")
 def test_pdf_failure_does_not_expose_path_or_record_success(self):
  row=self.report()
  with patch('app.simple_reports.generate_simple_service_pdf',side_effect=RuntimeError('C:/private/report-data')):
   r=self.call('/'+row['id']+'/pdf');self.assertEqual(r.status_code,503);self.assertNotIn('private',r.text)
  self.assertEqual(self.execute('SELECT count(*) FROM simple_service_report_events')[0][0],1)
 def test_export_limit_before_pdf_generation(self):
  self.report()
  with patch('app.simple_reports.export_rows',return_value=([{'employee_id':uuid4()} for _ in range(26)],None,None)):
   with patch('app.simple_reports.pdf_bytes') as generate:
    r=self.call('/export.zip');self.assertEqual(r.status_code,413);generate.assert_not_called()
 def test_safe_employee_filename(self):
  from app.simple_reports import filename
  from datetime import date
  for code in ['../../secret','X"\r\nInjected','',None]:
   name=filename({'employee_code':code,'employee_id':uuid4()},date(2026,10,25));self.assertNotIn('/',name);self.assertNotIn('..',name);self.assertNotIn('\r',name);self.assertTrue(name.endswith('.pdf'))
 def test_deactivated_employee_cannot_submit_or_read(self):
  row=self.report();self.assertEqual(self.update(self.person,active=False).status_code,200);self.assertEqual(self.submit().status_code,401);self.assertEqual(self.call('/'+row['id'],token=self.token).status_code,401)
 def test_no_identity_or_server_timestamp_override(self):
  for values in [dict(employee_id=str(uuid4())),dict(service_date='2000-01-01'),dict(mobile='1111111111'),dict(branch_id=str(uuid4()))]:self.assertEqual(self.submit(**values).status_code,422)
 def test_corrections_do_not_change_service_reports(self):
  row=self.report();before=self.execute('SELECT row_to_json(r)::text FROM simple_service_reports r')
  request=self.client.post('/api/v1/corrections',headers={**self.headers(self.token),'Idempotency-Key':str(uuid4())},json={'attendance_date':row['service_date'],'issue_type':'MISSING_ATTENDANCE','explanation':'Review day'});self.assertEqual(request.status_code,201,request.text)
  id=request.json()['id'];context=self.client.get('/api/v1/corrections/'+id,headers=self.headers()).json();r=self.client.post('/api/v1/corrections/'+id+'/approve',headers={**self.headers(),'Idempotency-Key':str(uuid4())},json={'outcome':'FULL_DAY','reason':'Verified day','expected_fingerprint':context['fingerprint'],'confirm':True,'expected_revision':1});self.assertEqual(r.status_code,200,r.text);self.assertEqual(before,self.execute('SELECT row_to_json(r)::text FROM simple_service_reports r'))
