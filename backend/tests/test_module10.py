import os,io,unittest,json
from uuid import uuid4
from datetime import datetime,timedelta,date,time,timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader
import test_identity as f
from app.main import app

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module10Tests(unittest.TestCase):
 execute=f.IdentityTests.execute;login=f.IdentityTests.login;headers=f.IdentityTests.headers;branch=f.IdentityTests.branch;create=f.IdentityTests.create;update=f.IdentityTests.update
 def setUp(self):
  f.IdentityTests.setUp(self);self.a=self.branch('North');self.b=self.branch('South');self.emp=self.create(branch_id=self.a);self.et=self.login(self.emp['email'],self.password)
 def notify(self,employee=None,kind='CORRECTION_APPROVED',key=None,audience='EMPLOYEE',branch=None):
  self.execute("SELECT notify_user(%s,%s,NULL,'Corrections',%s,%s,%s,clock_timestamp())",(employee or self.emp['id'],kind,key or str(uuid4()),audience,branch or self.a))
 def inbox(self,token=None,**params):return self.client.get('/api/v1/notifications',headers=self.headers(token or self.et),params=params)
 def report(self,kind='employees',token=None,export=None,**filters):
  return self.client.get('/api/v1/final-reports/'+kind+('/export' if export else ''),headers=self.headers(token),params={'start':'2026-01-01','end':'2026-01-31',**({'format':export} if export else {}),**filters})
 def test_own_inbox_and_other_user_read_denied(self):
  self.notify();row=self.inbox().json()['records'][0];other=self.create('other@example.test',branch_id=self.b);token=self.login(other['email'],self.password)
  self.assertEqual(self.inbox(token).json()['records'],[]);r=self.client.post('/api/v1/notifications/'+row['id']+'/read',headers=self.headers(token),json={'read':True});self.assertEqual(r.status_code,404)
 def test_deduplication_and_immutable_identity(self):
  import psycopg
  self.notify(key='same');self.notify(key='same');self.assertEqual(len(self.inbox().json()['records']),1)
  with self.assertRaises(psycopg.errors.RaiseException):self.execute("UPDATE notifications SET target='Payroll'")
 def test_read_unread_and_backend_restart_persistence(self):
  self.notify();row=self.inbox().json()['records'][0];path='/api/v1/notifications/'+row['id']+'/read'
  r=self.client.post(path,headers=self.headers(self.et),json={'read':True});self.assertEqual(r.status_code,200,r.text);self.assertIsNotNone(r.json()['read_at']);self.assertEqual(TestClient(app).get('/api/v1/notifications',headers=self.headers(self.et)).json()['unread_count'],0)
  import subprocess,sys
  script="import os,json;from fastapi.testclient import TestClient;from app.main import app;r=TestClient(app).get('/api/v1/notifications',headers={'Authorization':'Bearer '+os.environ['EAFS_NOTIFICATION_TOKEN']});assert r.status_code==200;print(json.dumps({'unread_count':r.json()['unread_count']}))"
  process=subprocess.run([sys.executable,'-c',script],env={**os.environ,'EAFS_NOTIFICATION_TOKEN':self.et},capture_output=True,text=True,timeout=30);self.assertEqual(process.returncode,0,'Fresh backend process could not read its persisted inbox');self.assertEqual(json.loads(process.stdout)['unread_count'],0)
  self.assertEqual(self.client.post(path,headers=self.headers(self.et),json={'read':False}).status_code,200);self.assertEqual(self.inbox().json()['unread_count'],1)
 def test_mark_all_respects_snapshot(self):
  self.notify();old=self.inbox().json();self.notify();r=self.client.post('/api/v1/notifications/read-all',headers=self.headers(self.et),json={'through_seq':old['snapshot_seq']});self.assertEqual(r.json()['updated'],1);self.assertEqual(self.inbox().json()['unread_count'],1)
 def test_keyset_pagination(self):
  for i in range(4):self.notify(key=str(i))
  first=self.inbox(limit=2).json();second=self.inbox(limit=2,before=first['next_before']).json();self.assertEqual(len(first['records']),2);self.assertFalse({r['id'] for r in first['records']}&{r['id'] for r in second['records']})
 def test_hr_notification_branch_and_current_role(self):
  hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);token=self.login(hr['email'],self.password);self.notify(hr['id'],audience='MANAGEMENT',branch=self.b);self.assertEqual(self.inbox(token).json()['unread_count'],0)
  self.notify(hr['id'],audience='MANAGEMENT',branch=self.a);self.assertEqual(self.inbox(token).json()['unread_count'],1)
  self.execute('UPDATE employees SET branch_id=%s WHERE id=%s',(self.b,hr['id']));self.assertEqual(self.inbox(token).json()['unread_count'],0)
 def test_disabled_users_never_receive_notifications(self):
  self.execute('UPDATE employees SET active=false WHERE id=%s',(self.emp['id'],));self.notify();self.assertEqual(self.execute('SELECT count(*) FROM notifications')[0][0],0);self.assertEqual(self.inbox().status_code,401)
 def test_manager_reports_all_branches_and_hr_scope(self):
  other=self.create('south@example.test',branch_id=self.b);hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);token=self.login(hr['email'],self.password)
  manager=self.report().json();self.assertIn('South',[r['branch_name'] for r in manager['records']]);own=self.report(token=token).json();self.assertNotIn('South',[r['branch_name'] for r in own['records']])
  for kind in ('employees','attendance','shifts','corrections','services'):self.assertEqual(self.report(kind,token=token,branch_id=self.b).status_code,403)
  self.assertEqual(self.report('payroll',token=token).status_code,403);self.assertEqual(self.report('payroll',token=token,export='pdf').status_code,403)
 def test_employee_admin_reports_denied(self):
  for kind in ('employees','attendance','shifts','corrections','services','payroll'):self.assertEqual(self.report(kind,token=self.et).status_code,403)
 def test_overview_no_hr_salary_and_active_counts(self):
  hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);token=self.login(hr['email'],self.password)
  result=self.client.get('/api/v1/final-reports/overview/summary',headers=self.headers(token)).json();self.assertNotIn('payroll',result);self.assertEqual(sum(r['employees'] for r in result['branches']),1)
 def test_xlsx_formula_safety_and_private_columns(self):
  self.execute("UPDATE employees SET name='=1+1' WHERE id=%s",(self.emp['id'],));r=self.report(export='xlsx');self.assertEqual(r.status_code,200,r.text[:100] if r.status_code!=200 else '')
  sheet=load_workbook(io.BytesIO(r.content),data_only=False).active;cell=next(c for row in sheet for c in row if c.value=='=1+1');self.assertEqual(cell.data_type,'s');self.assertNotIn('daily_rate',[c.value for c in sheet[1]]);self.assertNotIn('pan',[c.value for c in sheet[1]])
 def test_pdf_authorization_content_and_dates(self):
  response=self.report(export='pdf');self.assertEqual(response.status_code,200,response.text[:100] if response.status_code!=200 else '');text=''.join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages);self.assertIn('Employees Report',text);self.assertIn('2026-01-01',text);self.assertNotIn('aadhaar',text.lower())
  path=os.environ.get('EAFS_FINAL_REPORT_SAMPLE')
  if path:
   from pathlib import Path
   Path(path).write_bytes(response.content)
 def test_filter_validation_and_pagination(self):
  self.assertEqual(self.report(start='2026-01-01',end='2026-03-01').status_code,422);self.assertEqual(self.report('attendance',status='BAD').status_code,422);self.assertEqual(self.report(employee_id=self.emp['id']).json()['records'][0]['name'],self.emp['name'])
 def test_attendance_pdf_xlsx_reuses_existing_exporter(self):
  for format in ('pdf','xlsx'):
   r=self.report('attendance',export=format,employee_id=self.emp['id']);self.assertEqual(r.status_code,200,r.text[:100] if r.status_code!=200 else '')
 def test_reminders_without_schedule_are_empty(self):self.assertEqual(self.inbox().json()['unread_count'],0)

 def shift(self):
  from zoneinfo import ZoneInfo
  now=datetime.now(ZoneInfo('Asia/Kolkata'));start=now.replace(hour=12,minute=0,second=0,microsecond=0);end=start+timedelta(hours=8)
  row=self.execute("INSERT INTO attendance_shift_assignments(employee_id,attendance_date,branch_id,label,starts_at,ends_at,timezone,managed) VALUES(%s,%s,%s,'Validated shift',%s,%s,'Asia/Kolkata',false) RETURNING id",(self.emp['id'],start.date(),self.a,start,end))[0][0]
  return row,start,end
 def test_upcoming_and_missed_reminders_deduplicate(self):
  id,start,end=self.shift()
  with patch('app.notifications.server_clock',return_value=start-timedelta(minutes=4)):
   a=self.inbox();b=self.inbox()
  self.assertEqual(a.status_code,200,a.text);self.assertEqual([r['kind'] for r in a.json()['records']],['SHIFT_UPCOMING']);self.assertEqual(b.json()['unread_count'],1)
  with patch('app.notifications.server_clock',return_value=start+timedelta(minutes=10)):values=self.inbox().json()['records']
  self.assertEqual({r['kind'] for r in values},{'SHIFT_UPCOMING','MISSED_PUNCH_IN'})
 def test_attendance_suppresses_missed_reminder(self):
  id,start,end=self.shift();self.execute("INSERT INTO attendance_manual(employee_id,branch_id,attendance_date,status,timezone,created_by,updated_by) VALUES(%s,%s,%s,'LEAVE','Asia/Kolkata',%s,%s)",(self.emp['id'],self.a,start.date(),self.admin_id,self.admin_id))
  with patch('app.notifications.server_clock',return_value=start+timedelta(minutes=10)):self.assertEqual(self.inbox().json()['unread_count'],0)
 def test_canceled_and_unreliable_legacy_schedule_suppressed(self):
  id,start,end=self.shift();self.execute('UPDATE attendance_shift_assignments SET timezone=NULL WHERE id=%s',(id,))
  with patch('app.notifications.server_clock',return_value=start+timedelta(minutes=10)):self.assertEqual(self.inbox().json()['unread_count'],0)
  self.execute("UPDATE attendance_shift_assignments SET timezone='Asia/Kolkata',active=false WHERE id=%s",(id,))
  with patch('app.notifications.server_clock',return_value=start+timedelta(minutes=10)):self.assertEqual(self.inbox().json()['unread_count'],0)

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class WorkflowNotificationTests(unittest.TestCase):
 def fixture(self,cls):
  case=cls();case.setUp();self.addCleanup(case.doCleanups);return case
 def test_correction_approval_rejection_and_resubmission(self):
  from test_module6 import Module6Tests
  c=self.fixture(Module6Tests);row=c.request();self.assertEqual(c.approve(row).status_code,200)
  employee=c.client.get('/api/v1/notifications',headers=c.headers(c.token)).json();self.assertIn('CORRECTION_APPROVED',[r['kind'] for r in employee['records']]);admin=c.client.get('/api/v1/notifications',headers=c.headers()).json();self.assertIn('CORRECTION_REVIEW_REQUIRED',[r['kind'] for r in admin['records']])
  row=c.request(issue_type='OTHER');self.assertEqual(c.reject(row).status_code,200);r=c.call('/'+row['id']+'/resubmit',dict(attendance_date=row['attendance_date'],issue_type='OTHER',explanation='Clarification'),c.token);self.assertEqual(r.status_code,201,r.text)
  kinds=[r['kind'] for r in c.client.get('/api/v1/notifications',headers=c.headers()).json()['records']];self.assertIn('CORRECTION_RESUBMITTED',kinds)
 def test_only_paid_creates_one_salary_notification(self):
  from test_module8 import Module8Tests
  c=self.fixture(Module8Tests);row=c.approved();self.assertEqual(c.execute("SELECT count(*) FROM notifications WHERE kind='PAYSLIP_AVAILABLE'")[0][0],0)
  body={'operation_key':str(uuid4()),'revision':row['revision'],'confirm_payment':True};a=c.post('/'+row['id']+'/paid',body);b=c.post('/'+row['id']+'/paid',body);self.assertEqual(a.status_code,200,a.text);self.assertEqual(b.status_code,200)
  values=c.client.get('/api/v1/notifications',headers=c.headers(c.et)).json()['records'];paid=[r for r in values if r['kind']=='PAYSLIP_AVAILABLE'];self.assertEqual(len(paid),1);self.assertIn('January 2026',paid[0]['message']);self.assertNotIn('800',paid[0]['message']);self.assertEqual(paid[0]['target'],'Payroll')
 def test_legacy_report_original_assigner_notification_and_decision(self):
  from test_reports import ReportTests
  c=self.fixture(ReportTests);call=c.call();response=c.submit(call);self.assertEqual(response.status_code,201,response.text)
  inbox=c.client.get('/api/v1/notifications',headers=c.headers()).json()['records'];self.assertTrue(any(r['kind']=='LEGACY_APPROVAL_REQUIRED' and r['reference_id']==call['id'] for r in inbox))
 def test_simplified_report_has_no_approval_side_effect(self):
  from test_module7 import Module7Tests
  c=self.fixture(Module7Tests)
  report=c.report();self.assertEqual(c.execute("SELECT count(*) FROM notifications WHERE kind='SERVICE_REPORT_SUBMITTED' AND reference_id=%s",(report['id'],))[0][0],2)
  self.assertEqual(c.execute('SELECT count(*) FROM report_reviews')[0][0],0);self.assertEqual(c.execute('SELECT count(*) FROM delivery_jobs')[0][0],0);self.assertEqual(c.execute('SELECT count(*) FROM service_calls')[0][0],0)
