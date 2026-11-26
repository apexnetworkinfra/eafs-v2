"""Module 6 real PostgreSQL integration; isolated random schemas only."""
import os,unittest
from datetime import date,datetime,time,timedelta
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch
import test_attendance as f

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module6Tests(unittest.TestCase):
 setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
 create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
 post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch
 def today(self):return self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
 def call(self,path='',body=None,token=None,method='POST',key=None,**params):return self.client.request(method,'/api/v1/corrections'+path,headers={**self.headers(token),'Idempotency-Key':str(key or uuid4())},json=body,params=params)
 def submit(self,**values):
  body=dict(attendance_date=str(self.today()),issue_type='MISSING_ATTENDANCE',explanation='Employee explanation');body.update(values);return self.call(body=body,token=self.token)
 def request(self,**values):
  r=self.submit(**values);self.assertEqual(r.status_code,201,r.text);return r.json()
 def context(self,row,token=None):
  r=self.call('/'+row['id'],token=token,method='GET');self.assertEqual(r.status_code,200,r.text);return r.json()
 def approve(self,row,token=None,**values):
  detail=self.context(row,token);body=dict(outcome='FULL_DAY',reason='Verified administrative attendance',expected_fingerprint=detail['fingerprint'],confirm=True,expected_revision=row['revision']);body.update(values);return self.call('/'+row['id']+'/approve',body,token)
 def reject(self,row):return self.call('/'+row['id']+'/reject',dict(expected_revision=row['revision'],confirm=True,reason='Clarify missing evidence'))
 def test_current_month_reason_duplicate_and_idempotency(self):
  r=self.request();self.assertEqual(r['status'],'PENDING');self.assertEqual(self.submit().status_code,409)
  self.assertEqual(self.submit(explanation='   ',issue_type='OTHER').status_code,422)
  body=dict(attendance_date=str(self.today()),issue_type='OTHER',explanation='Another issue');key=uuid4();a=self.call(body=body,token=self.token,key=key);b=self.call(body=body,token=self.token,key=key);self.assertEqual(a.json(),b.json())
 def test_previous_month_and_future_rejected(self):
  previous=self.today().replace(day=1)-timedelta(days=1)
  self.assertEqual(self.submit(attendance_date=str(previous)).status_code,422)
  self.assertEqual(self.submit(attendance_date=str(self.today()+timedelta(days=1))).status_code,422)
 def test_employee_privacy_and_admin_actions_denied(self):
  row=self.request();other=self.create('private@test.example');token=self.login(other['email'],self.password)
  self.assertEqual(self.call('/'+row['id'],token=token,method='GET').status_code,404)
  self.assertEqual(self.approve(row,self.token).status_code,403)
  self.assertEqual(self.call(method='GET',token=token).json()['records'],[])
 def test_hr_scope_and_manager_all_branches(self):
  row=self.request();hr=self.create('hr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);own=self.login(hr['email'],self.password)
  other=self.create('otherhr@test.example',role='LOCATION_ADMIN');foreign=self.login(other['email'],self.password)
  self.assertEqual(self.call('/'+row['id'],token=foreign,method='GET').status_code,404)
  self.assertEqual(self.call(method='GET',token=foreign,branch_id=self.person['branch_id']).status_code,403)
  self.assertEqual(len(self.call(method='GET').json()['records']),1)
  self.assertEqual(self.approve(row,own).status_code,200)
 def test_approval_manual_overlay_and_payroll_view(self):
  row=self.request();r=self.approve(row);self.assertEqual(r.status_code,200,r.text)
  state=self.context(row)['attendance'];self.assertEqual(state['state'],'FULL_DAY');self.assertEqual(state['payable_duration_microseconds'],28800000000);self.assertIsNone(state['punched_in_at'])
  self.assertEqual(self.execute('SELECT payable_duration_microseconds FROM payroll_authoritative_attendance')[0][0],28800000000)
  self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],0)
  self.assertEqual(self.approve(row).status_code,409)
 def test_reject_resubmit_history(self):
  row=self.request();self.assertEqual(self.reject(row).status_code,200)
  self.assertEqual(self.execute('SELECT count(*) FROM attendance_adjustments')[0][0],0)
  body=dict(attendance_date=row['attendance_date'],issue_type=row['issue_type'],explanation='Revised explanation')
  r=self.call('/'+row['id']+'/resubmit',body,self.token);self.assertEqual(r.status_code,201,r.text);self.assertEqual(r.json()['previous_request_id'],row['id'])
  self.assertEqual(self.call('/'+row['id']+'/resubmit',body,self.token).status_code,409)
  self.assertEqual(self.context(row)['request']['explanation'],'Employee explanation')
 def test_resubmit_after_month_end_denied(self):
  row=self.request();self.reject(row)
  nextmonth=(self.today().replace(day=28)+timedelta(days=4)).replace(day=1)
  with patch('app.corrections.organization_today',return_value=nextmonth):
   r=self.call('/'+row['id']+'/resubmit',dict(attendance_date=row['attendance_date'],issue_type=row['issue_type'],explanation='Late resubmission'),self.token);self.assertEqual(r.status_code,422,r.text)
 def test_pending_after_month_end_can_be_approved(self):
  row=self.request();nextmonth=(self.today().replace(day=28)+timedelta(days=4)).replace(day=1)
  with patch('app.corrections.organization_today',return_value=nextmonth):self.assertEqual(self.approve(row).status_code,200)
 def paid(self):self.execute('INSERT INTO payroll_period_locks(employee_id,period,paid_at,paid_by,payment_reference) VALUES(%s,%s,clock_timestamp(),%s,%s)',(self.person['id'],self.today().replace(day=1),self.admin_id,'ISOLATED TEST ONLY'))
 def test_paid_blocks_submit_and_approval(self):
  row=self.request();self.paid();self.assertEqual(self.submit(issue_type='OTHER').status_code,409)
  self.assertEqual(self.approve(row).status_code,409);self.assertEqual(self.context(row)['request']['status'],'PENDING');self.assertEqual(self.execute('SELECT count(*) FROM attendance_adjustments')[0][0],0)
 def test_rejection_preserves_captured_evidence(self):
  attendance=self.punch();before=self.execute('SELECT row_to_json(a)::text FROM attendance a');row=self.request(issue_type='MISSING_OUT');self.assertEqual(self.reject(row).status_code,200);self.assertEqual(before,self.execute('SELECT row_to_json(a)::text FROM attendance a'))
 def test_times_preserve_raw_gps_and_recalculate_late_and_cap(self):
  day=self.today()-timedelta(days=1);start=datetime.combine(day,time(8),__import__('zoneinfo').ZoneInfo('Asia/Kolkata'));end=start+timedelta(hours=10)
  id=self.execute("INSERT INTO attendance(employee_id,punched_in_at,punched_out_at,selfie_storage_key,in_lat,in_lon,out_lat,out_lon,capture_version,attendance_date,shift_start_at,shift_end_at,shift_label) VALUES(%s,%s,%s,'synthetic.jpg',1,2,3,4,0,%s,%s,%s,'Historical shift') RETURNING id",(self.person['id'],start,end,day,start+timedelta(hours=1),end))[0][0]
  before=self.execute('SELECT row_to_json(a)::text FROM attendance a');row=self.request(attendance_date=str(day));r=self.approve(row,outcome='TIMES',punch_in=(start+timedelta(hours=1,minutes=12)).isoformat(),punch_out=(end+timedelta(hours=1)).isoformat());self.assertEqual(r.status_code,200,r.text)
  state=self.context(row)['attendance'];self.assertEqual(state['late_status'],'LATE');self.assertEqual(state['payable_duration_microseconds'],28800000000);self.assertEqual(state['working_duration_microseconds'],35280000000);self.assertEqual(before,self.execute('SELECT row_to_json(a)::text FROM attendance a'))
 def test_invalid_time_approval_is_atomic(self):
  row=self.request();r=self.approve(row,outcome='TIMES',punch_in=None,punch_out=None);self.assertEqual(r.status_code,422,r.text)
  self.assertEqual(self.context(row)['request']['status'],'PENDING');self.assertEqual(self.execute('SELECT count(*) FROM attendance_adjustments')[0][0],0)
 def test_missing_out_adjustment_closes_without_fabricating_evidence(self):
  raw=self.punch();row=self.request(issue_type='MISSING_OUT');r=self.approve(row);self.assertEqual(r.status_code,200,r.text)
  original=self.execute('SELECT punched_out_at,out_location,administratively_closed FROM attendance')[0];self.assertEqual(original,(None,None,True))
  self.assertEqual(self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token)).json()['state'],'COMPLETED')
  self.assertEqual(self.post('/'+raw['id']+'/punch-out',{'location':self.loc}).status_code,409)
 def test_stale_fingerprint_blocks(self):
  row=self.request();self.assertEqual(self.approve(row,expected_fingerprint='0'*64).status_code,409)
 def test_concurrent_approve_reject_one_decision(self):
  row=self.request();context=self.context(row);body=dict(outcome='HALF_DAY',reason='Confirmed review',expected_fingerprint=context['fingerprint'],confirm=True,expected_revision=1)
  with ThreadPoolExecutor(2) as pool:
   results=list(pool.map(lambda path:self.call('/'+row['id']+path,body if path=='/approve' else dict(expected_revision=1,confirm=True)),['/approve','/reject']))
  self.assertEqual(sorted(r.status_code for r in results),[200,409])
 def test_exception_previous_month_and_own_branch(self):
  day=self.today().replace(day=1)-timedelta(days=1);ctx=self.call('/exception-context',method='GET',employee_id=self.person['id'],day=str(day));self.assertEqual(ctx.status_code,200,ctx.text)
  body=dict(employee_id=self.person['id'],attendance_date=str(day),outcome='HALF_DAY',reason='Authorized prior-month exception',expected_fingerprint=ctx.json()['fingerprint'],confirm=True)
  r=self.call('/exception',body);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['new_state']['payable_duration_microseconds'],14400000000)
 def test_history_and_durable_events_immutable(self):
  row=self.request();self.approve(row);self.assertGreater(self.execute('SELECT count(*) FROM correction_events')[0][0],1)
  import psycopg
  for table in ['attendance_adjustments','correction_audit','correction_events','correction_commands']:
   with self.assertRaises(psycopg.errors.RaiseException):self.execute('DELETE FROM '+table)
 def test_manual_api_cannot_bypass_paid_or_overlay(self):
  self.paid();r=self.client.post('/api/v1/attendance-management/manual',headers=self.headers(),json=dict(employee_id=self.person['id'],attendance_date=str(self.today()),status='FULL_DAY'));self.assertEqual(r.status_code,409,r.text)
 def test_no_fake_times_or_confirmation(self):
  row=self.request();self.assertEqual(self.approve(row,confirm=False).status_code,422)
  self.assertEqual(self.approve(row,punch_in=datetime.now().isoformat()).status_code,422)
 def test_holiday_semantics_preserved(self):
  self.execute("INSERT INTO attendance_day_rules(branch_id,attendance_date,kind,label) VALUES(%s,%s,'HOLIDAY','Existing holiday')",(self.person['branch_id'],self.today()))
  row=self.request();self.assertEqual(self.approve(row,outcome='LEAVE').status_code,200);state=self.context(row)['attendance'];self.assertEqual(state['day_off']['kind'],'HOLIDAY');self.assertEqual(state['payable_duration_microseconds'],0)

 def test_paid_transition_and_review_use_same_transaction_lock(self):
  import psycopg
  from psycopg.rows import dict_row
  from app.identity import lock_identity
  from app.correction_policy import unpaid_period
  row=self.request();context=self.context(row);body=dict(outcome='FULL_DAY',reason='Verified review',expected_fingerprint=context['fingerprint'],confirm=True,expected_revision=1)
  with ThreadPoolExecutor(1) as pool:
   with psycopg.connect(self.url,row_factory=dict_row) as conn:
    lock_identity(conn);unpaid_period(conn,self.person['id'],self.today())
    conn.execute('INSERT INTO payroll_period_locks(employee_id,period,paid_at,paid_by) VALUES(%s,%s,clock_timestamp(),%s)',(self.person['id'],self.today().replace(day=1),self.admin_id))
    result=pool.submit(self.call,'/'+row['id']+'/approve',body)
   response=result.result(timeout=15)
  self.assertEqual(response.status_code,409,response.text);self.assertEqual(self.context(row)['request']['status'],'PENDING')
 def test_database_failure_rolls_back_decision_and_adjustment(self):
  import psycopg
  captured=self.punch();row=self.request(issue_type='MISSING_OUT')
  self.execute("CREATE FUNCTION fail_decision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Isolated deliberate test failure'; END $$")
  self.execute('CREATE TRIGGER fail_decision BEFORE UPDATE ON attendance_correction_requests FOR EACH ROW EXECUTE FUNCTION fail_decision()')
  with self.assertRaises(psycopg.errors.RaiseException):self.approve(row)
  self.assertEqual(self.context(row)['request']['status'],'PENDING');self.assertEqual(self.execute('SELECT count(*) FROM attendance_adjustments')[0][0],0);self.assertFalse(self.execute('SELECT administratively_closed FROM attendance')[0][0])
 def test_manual_overlay_blocks_duplicate_manual_and_punch(self):
  row=self.request();self.assertEqual(self.approve(row).status_code,200)
  manual=self.client.post('/api/v1/attendance-management/manual',headers=self.headers(),json=dict(employee_id=self.person['id'],attendance_date=str(self.today()),status='FULL_DAY'));self.assertEqual(manual.status_code,409,manual.text)
  photo=self.photo().json();self.assertEqual(self.post('/punch-in',dict(selfie_upload_id=photo['upload_id'],location=self.loc)).status_code,409)
 def test_corrected_missing_out_does_not_block_next_day(self):
  from zoneinfo import ZoneInfo
  captured=self.punch();row=self.request(issue_type='MISSING_OUT');self.assertEqual(self.approve(row).status_code,200)
  tomorrow=datetime.combine(self.today()+timedelta(days=1),time(9),ZoneInfo('Asia/Kolkata'))
  with patch('app.attendance.server_clock',return_value=tomorrow):self.punch()
  self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],2)
  self.assertIsNone(self.execute('SELECT punched_out_at FROM attendance WHERE id=%s',(captured['id'],))[0][0])
 def test_no_lunch_deduction(self):
  from zoneinfo import ZoneInfo
  day=self.today()-timedelta(days=1);start=datetime.combine(day,time(9),ZoneInfo('Asia/Kolkata'));end=start+timedelta(hours=7,minutes=30)
  row=self.request(attendance_date=str(day));r=self.approve(row,outcome='TIMES',punch_in=start.isoformat(),punch_out=end.isoformat());self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['adjustment']['new_state']['payable_duration_microseconds'],27000000000)
 def test_historical_branch_controls_review_after_current_branch_changes(self):
  self.punch();original=self.person['branch_id'];oldhr=self.create('oldhr@test.example',role='LOCATION_ADMIN',branch_id=original);oldtoken=self.login(oldhr['email'],self.password)
  other=self.branch('Other historical test branch');self.execute('UPDATE employees SET branch_id=%s WHERE id=%s',(other,self.person['id']))
  newhr=self.create('newhr@test.example',role='LOCATION_ADMIN',branch_id=other);newtoken=self.login(newhr['email'],self.password)
  row=self.request(issue_type='MISSING_OUT');self.assertEqual(row['branch_id'],original)
  self.assertEqual(self.call('/'+row['id'],token=newtoken,method='GET').status_code,404)
  self.assertEqual(self.approve(row,oldtoken).status_code,200)
 def test_audit_endpoint_scope_and_employee_events(self):
  row=self.request();self.approve(row)
  history=self.call('/audit',method='GET',token=self.token);self.assertEqual(history.status_code,200,history.text);self.assertGreater(len(history.json()['records']),1)
  self.assertEqual(self.call('/events',method='GET',token=self.token).json()[0]['kind'],'APPROVED')
  other=self.create('nohistory@test.example');token=self.login(other['email'],self.password);self.assertEqual(self.call('/audit',method='GET',token=token).json()['records'],[])
 def test_ambiguous_historical_branch_never_guessed(self):
  # Model a legacy unknown-branch capture in this isolated schema only.
  self.execute('ALTER TABLE attendance DISABLE TRIGGER attendance_branch')
  try:self.execute("INSERT INTO attendance(employee_id,punched_in_at,selfie_storage_key,in_lat,in_lon,capture_version,branch_id) VALUES(%s,clock_timestamp(),'synthetic.jpg',1,2,0,NULL)",(self.person['id'],))
  finally:self.execute('ALTER TABLE attendance ENABLE TRIGGER attendance_branch')
  self.assertEqual(self.submit().status_code,409)

 def test_paid_period_blocks_direct_capture_mutations(self):
  captured=self.punch();self.paid();r=self.post('/'+captured['id']+'/punch-out',{'location':self.loc});self.assertEqual(r.status_code,409,r.text)
  self.assertIsNone(self.execute('SELECT punched_out_at FROM attendance')[0][0])

 def test_dashboard_uses_authoritative_adjustments(self):
  row=self.request();self.assertEqual(self.approve(row).status_code,200)
  other=self.create('overlay-dashboard@test.example');self.person=other;self.token=self.login(other['email'],self.password);self.punch();row=self.request(issue_type='MISSING_OUT');self.assertEqual(self.approve(row,outcome='LEAVE').status_code,200)
  r=self.client.get('/api/v1/admin/dashboard/attendance',headers=self.headers(),params={'start':str(self.today()),'end':str(self.today())});self.assertEqual(r.status_code,200,r.text)
  self.assertEqual(r.json()['kpis']['present'],1);self.assertEqual(r.json()['kpis']['on_duty'],0);self.assertEqual(r.json()['records'][0]['state'],'LEAVE')
