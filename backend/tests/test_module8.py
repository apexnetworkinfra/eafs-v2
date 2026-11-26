import os,json,base64,secrets,unittest,io
from datetime import date
from uuid import uuid4
from unittest.mock import patch
from pypdf import PdfReader
import test_identity as f
from app.payroll import Command,execute
from app.payroll_source import calculate
from app.db import database
from psycopg.types.json import Jsonb

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module8Tests(unittest.TestCase):
    execute=f.IdentityTests.execute;login=f.IdentityTests.login;headers=f.IdentityTests.headers;branch=f.IdentityTests.branch;create=f.IdentityTests.create
    def setUp(self):
        f.IdentityTests.setUp(self);self.keys=patch.dict(os.environ,{'JOINING_DATA_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()});self.keys.start();self.addCleanup(self.keys.stop)
        self.a=self.branch('North');self.b=self.branch('South');self.emp=self.create(branch_id=self.a);self.employee=self.emp['id'];self.et=self.login(self.emp['email'],self.password);self.hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);self.ht=self.login(self.hr['email'],self.password)
        from app.joining import encrypt
        id=uuid4();data={'joining_date':'2026-01-31','daily_rate':'123.00'}
        self.execute("INSERT INTO joining_records(id,employee_id,branch_id,status,name,email,encrypted_profile,created_by) VALUES(%s,%s,%s,'COMPLETE','Employee','employee@example.test',%s,%s)",(id,self.employee,self.a,encrypt(json.dumps(data).encode(),id),self.admin_id))
        self.execute("INSERT INTO attendance_manual(employee_id,branch_id,attendance_date,status,timezone,created_by,updated_by,reason) VALUES(%s,%s,'2026-01-31','FULL_DAY','Asia/Kolkata',%s,%s,'Payroll test')",(self.employee,self.a,self.admin_id,self.admin_id))
    def post(self,path,body,token=None):return self.client.post('/api/v1/payroll'+path,headers=self.headers(token),json=body)
    def get(self,path='',token=None,**params):return self.client.get('/api/v1/payroll'+path,headers=self.headers(token),params=params)
    def rate(self,amount='800.00',effective='2026-01-01'):
        r=self.post('/rates/'+self.employee,{'daily_rate':amount,'effective_from':effective,'reason':'Approved rate'});self.assertEqual(r.status_code,201,r.text);return r.json()
    def generate(self):
        r=self.post('/generate',{'period':'2026-01-01'});self.assertEqual(r.status_code,200,r.text);return next(v for v in r.json() if v['employee_id']==self.employee)
    def command(self,row,action,**extra):return self.post('/'+row['id']+'/'+action,{'operation_key':str(uuid4()),'revision':row['revision'],**extra})
    def approved(self):
        self.rate();row=self.generate();r=self.command(row,'approve');self.assertEqual(r.status_code,200,r.text);return r.json()
    def paid(self):
        row=self.approved();r=self.command(row,'paid',confirm_payment=True);self.assertEqual(r.status_code,200,r.text);return r.json()
    def test_manager_rate_generation_joining_and_idempotency(self):
        self.rate();row=self.generate();self.assertEqual(row['earnings'],'800.00');self.assertEqual(len(row['snapshot']['days']),1);self.assertEqual(self.generate()['id'],row['id'])
    def test_missing_rate_blocks_approval(self):
        row=self.generate();self.assertTrue(row['snapshot']['issues']);self.assertEqual(self.command(row,'approve').status_code,409)
    def test_hr_and_employee_denied_every_admin_endpoint(self):
        for token in (self.ht,self.et):
            self.assertEqual(self.get('/policy',token).status_code,403);self.assertEqual(self.get('/rates/'+self.employee,token).status_code,403);self.assertEqual(self.get(token=token,period='2026-01-01').status_code,403)
            self.assertEqual(self.post('/generate',{'period':'2026-01-01'},token).status_code,403)
    def test_policy_no_default_and_explicit_overlap(self):
        self.assertIsNone(self.get('/policy').json()['current']);body={'weekly_off_paid':True,'holiday_paid':False,'overlap_confirmed':False,'effective_from':'2026-01-01','reason':'Manager decision'}
        self.assertEqual(self.post('/policy',body).status_code,422);body['overlap_confirmed']=True;self.assertEqual(self.post('/policy',body).status_code,201)
        self.assertFalse(self.get('/policy').json()['current']['holiday_paid'])
    def test_rate_effective_date_not_legacy_profile(self):
        self.rate('100.00','2026-01-01');self.rate('900.00','2026-02-01');self.assertEqual(self.generate()['earnings'],'100.00')
    def test_paid_only_own_payslip_and_private_pdf(self):
        row=self.approved();self.assertEqual(self.get('/my-payslips',self.et).json(),[]);self.assertEqual(self.get('/'+row['id']+'/payslip.pdf',self.et).status_code,404)
        row=self.command(row,'paid',confirm_payment=True).json();self.assertEqual(len(self.get('/my-payslips',self.et).json()),1)
        response=self.get('/'+row['id']+'/payslip.pdf',self.et);self.assertEqual(response.status_code,200);text=''.join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages);self.assertIn('800.00',text);self.assertIn('Salary Payslip',text);self.assertNotIn('aadhaar',text.lower())
        other=self.create('other@example.test',branch_id=self.a);token=self.login(other['email'],self.password);self.assertEqual(self.get('/'+row['id']+'/payslip.pdf',token).status_code,404);self.assertEqual(self.get('/'+row['id']+'/payslip.pdf',self.ht).status_code,403)
        sample=os.environ.get('EAFS_PAYROLL_SAMPLE')
        if sample:
            from pathlib import Path
            Path(sample).write_bytes(response.content)
    def test_paid_immutable_after_rate_and_policy_change(self):
        row=self.paid();before=self.get('/'+row['id']+'/payslip.pdf',self.et).content;self.rate('999.00');self.assertEqual(before,self.get('/'+row['id']+'/payslip.pdf',self.et).content);self.assertEqual(self.command(row,'recalculate').status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],1)
    def test_mark_paid_requires_confirmation(self):self.assertEqual(self.command(self.approved(),'paid').status_code,422)
    def test_adjustments_and_negative_rejection(self):
        self.rate();row=self.generate();self.assertEqual(self.command(row,'adjust',kind='DEDUCTION',amount='900',reason='Deduction').status_code,422)
        r=self.command(row,'adjust',kind='ADDITION',amount='50.25',reason='Allowance');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['final_amount'],'850.25')
    def test_approved_source_change_requires_revalidation(self):
        row=self.approved();self.rate('801.00');self.assertEqual(self.command(row,'paid',confirm_payment=True).status_code,409);r=self.command(row,'reopen');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['status'],'DRAFT')
    def test_duplicate_paid_command_deduplicates(self):
        row=self.approved();body={'operation_key':str(uuid4()),'revision':row['revision'],'confirm_payment':True};a=self.post('/'+row['id']+'/paid',body);b=self.post('/'+row['id']+'/paid',body);self.assertEqual(a.status_code,200,a.text);self.assertEqual(a.json(),b.json());self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],1)
    def test_paid_period_uses_module6_lock(self):
        self.paid()
        from fastapi import HTTPException
        from app.correction_policy import unpaid_period
        with self.assertRaises(HTTPException):
            with database() as conn:unpaid_period(conn,self.employee,date(2026,1,31))
    def test_disabled_excluded(self):
        self.execute('UPDATE employees SET active=false WHERE id=%s',(self.employee,));self.assertEqual(self.post('/generate',{'period':'2026-01-01'}).json(),[])
    def test_hr_salary_field_denied_and_hidden(self):
        joining=self.execute('SELECT id FROM joining_records WHERE employee_id=%s',(self.employee,))[0][0];r=self.client.get('/api/v1/joining/'+str(joining),headers=self.headers(self.ht));self.assertEqual(r.status_code,200,r.text);self.assertNotIn('daily_rate',r.json());r=self.client.post('/api/v1/joining',headers=self.headers(self.ht),json={'daily_rate':'100'});self.assertEqual(r.status_code,403)
        draft=self.client.post('/api/v1/joining',headers=self.headers(),json={'name':'Rate preservation','branch_id':self.a,'daily_rate':'555.00'}).json()
        update=self.client.put('/api/v1/joining/'+draft['id'],headers=self.headers(self.ht),json={'name':'HR edited','branch_id':self.a});self.assertEqual(update.status_code,200,update.text);self.assertNotIn('daily_rate',update.json())
        preserved=self.client.get('/api/v1/joining/'+draft['id'],headers=self.headers()).json();self.assertEqual(preserved['daily_rate'],'555.00')
    def test_month_must_start_first(self):self.assertEqual(self.post('/generate',{'period':'2026-01-02'}).status_code,422)

    def test_bulk_partial_failure_and_paid(self):
        self.rate();row=self.generate();body={'operation_key':str(uuid4()),'action':'approve','items':[{'id':row['id'],'revision':row['revision']},{'id':str(uuid4()),'revision':1}]}
        r=self.post('/bulk',body);self.assertEqual(r.status_code,200,r.text);self.assertEqual([x['status'] for x in r.json()['results']],['SUCCESS','REJECTED']);approved=r.json()['results'][0]['payroll']
        body.update(operation_key=str(uuid4()),action='paid',items=[{'id':row['id'],'revision':approved['revision']}],confirm_payment=True);r=self.post('/bulk',body);self.assertEqual(r.json()['results'][0]['status'],'SUCCESS');self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],1)
    def test_policy_effective_dates_and_holiday_overlap(self):
        self.execute("UPDATE attendance_manual SET status='LEAVE' WHERE employee_id=%s",(self.employee,))
        self.rate();body={'weekly_off_paid':True,'holiday_paid':True,'overlap_confirmed':True,'effective_from':'2026-01-01','reason':'Initial policy'};self.post('/policy',body)
        row=self.generate();self.assertEqual(row['earnings'],'0.00');self.assertEqual(row['snapshot']['summary']['leave_days'],1)
    def test_approved_correction_changes_draft_and_invalidates_approval(self):
        row=self.approved()
        self.execute("INSERT INTO attendance_adjustments(employee_id,branch_id,attendance_date,actor_id,actor_role,reason,prior_state,new_state) VALUES(%s,%s,'2026-01-31',%s,'MANAGER','Audited payroll correction','{}',%s)",(self.employee,self.a,self.admin_id,Jsonb({'state':'HALF_DAY','working_duration_microseconds':None,'payable_duration_microseconds':14400000000,'late_status':'NOT_APPLICABLE'})))
        self.assertEqual(self.command(row,'paid',confirm_payment=True).status_code,409);r=self.command(row,'reopen');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['earnings'],'400.00')
    def test_concurrent_mark_paid_has_one_notification_and_lock(self):
        from concurrent.futures import ThreadPoolExecutor
        row=self.approved()
        with ThreadPoolExecutor(2) as pool:responses=list(pool.map(lambda _:self.command(row,'paid',confirm_payment=True),range(2)))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409]);self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],1);self.assertEqual(self.execute('SELECT count(*) FROM payroll_period_locks WHERE paid_at IS NOT NULL')[0][0],1)
    def test_paid_sql_update_and_lock_reset_denied(self):
        import psycopg
        row=self.paid()
        with self.assertRaises(psycopg.errors.RaiseException):self.execute("UPDATE payrolls SET earnings=1 WHERE id=%s",(row['id'],))
        with self.assertRaises(psycopg.errors.RaiseException):self.execute('UPDATE payroll_period_locks SET paid_at=NULL,paid_by=NULL WHERE employee_id=%s',(self.employee,))
    def test_cross_branch_manager_and_filter(self):
        self.rate();row=self.generate();self.assertEqual(len(self.get(period='2026-01-01',branch_id=self.a).json()),1);self.assertEqual(self.get(period='2026-01-01',branch_id=self.b).json(),[]);self.assertEqual(self.get(period='2026-01-01',q='not found').json(),[])
    def test_pdf_failure_rolls_back_paid(self):
        row=self.approved()
        with patch('app.payroll_pdf.payslip',side_effect=OSError('isolated failure')):r=self.command(row,'paid',confirm_payment=True)
        self.assertEqual(r.status_code,503);self.assertEqual(self.execute('SELECT status FROM payrolls WHERE id=%s',(row['id'],))[0][0],'APPROVED');self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],0)

    def test_export_manager_only(self):
        self.rate();self.generate();response=self.get('/exports/monthly.pdf',period='2026-01-01');self.assertEqual(response.status_code,200,response.text[:200] if response.status_code!=200 else '');self.assertTrue(response.content.startswith(b'%PDF-'))
        self.assertEqual(self.get('/exports/monthly.pdf',self.ht,period='2026-01-01').status_code,403);self.assertEqual(self.get('/exports/monthly.pdf',self.et,period='2026-01-01').status_code,403)
    def test_policy_calendar_effective_dates(self):
        from app.joining import encrypt
        id=self.execute('SELECT id FROM joining_records WHERE employee_id=%s',(self.employee,))[0][0];self.execute('UPDATE joining_records SET encrypted_profile=%s WHERE id=%s',(encrypt(json.dumps({'joining_date':'2026-01-25'}).encode(),id),id))
        for day in range(27,31):self.execute("INSERT INTO attendance_manual(employee_id,branch_id,attendance_date,status,timezone,created_by,updated_by) VALUES(%s,%s,%s,'FULL_DAY','Asia/Kolkata',%s,%s)",(self.employee,self.a,date(2026,1,day),self.admin_id,self.admin_id))
        self.execute("INSERT INTO scheduled_holidays(name,holiday_date,branch_id,updated_by) VALUES('Holiday','2026-01-26',%s,%s)",(self.a,self.admin_id))
        self.rate();body={'weekly_off_paid':True,'holiday_paid':True,'overlap_confirmed':True,'effective_from':'2026-01-01','reason':'Approved policy'};self.assertEqual(self.post('/policy',body).status_code,201)
        body.update(holiday_paid=False,effective_from='2026-01-26');self.post('/policy',body)
        row=self.generate();self.assertEqual(row['snapshot']['summary']['paid_weekly_off_days'],1);self.assertEqual(row['snapshot']['summary']['unpaid_holiday_days'],1);self.assertEqual(row['earnings'],'4800.00')
    def test_mark_paid_waits_for_correction_and_revalidates(self):
        import psycopg
        from psycopg.rows import dict_row
        from concurrent.futures import ThreadPoolExecutor
        from app.identity import lock_identity
        from app.correction_policy import unpaid_period
        row=self.approved()
        with ThreadPoolExecutor(1) as pool:
            with psycopg.connect(self.url,row_factory=dict_row) as conn:
                lock_identity(conn);unpaid_period(conn,self.employee,date(2026,1,31))
                conn.execute("INSERT INTO attendance_adjustments(employee_id,branch_id,attendance_date,actor_id,actor_role,reason,prior_state,new_state) VALUES(%s,%s,'2026-01-31',%s,'MANAGER','Correction race','{}',%s)",(self.employee,self.a,self.admin_id,Jsonb({'state':'HALF_DAY','working_duration_microseconds':None,'payable_duration_microseconds':14400000000,'late_status':'NOT_APPLICABLE'})))
                future=pool.submit(self.command,row,'paid',confirm_payment=True)
            response=future.result(timeout=20)
        self.assertEqual(response.status_code,409,response.text);self.assertEqual(self.execute('SELECT count(*) FROM payroll_notifications')[0][0],0)
