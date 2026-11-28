"""Step 7: settings, branch transfers, Excel registers and the salary run; real PostgreSQL only."""
import io,os,unittest
from datetime import date,timedelta
from uuid import uuid4
from PIL import Image
from openpyxl import load_workbook
import test_attendance as f
import test_module8 as m8

def png(colour='red'):
    out=io.BytesIO();Image.new('RGB',(40,20),colour).save(out,'PNG');return out.getvalue()

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Step7Tests(unittest.TestCase):
    setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
    create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
    post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch

    def today(self):return self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
    def api(self,method,path,body=None,token=None,**params):return self.client.request(method,'/api/v1'+path,headers=self.headers(token),json=body,params=params)
    def ok(self,r,code=200):
        self.assertEqual(r.status_code,code,r.text);return r.json()
    def hr(self,branch=None):
        person=self.create('hr'+uuid4().hex[:6]+'@test.example',role='LOCATION_ADMIN',branch_id=branch or self.person['branch_id']);return self.login(person['email'],self.password)
    def attendance(self,**values):
        body=dict(punch_out_min_minutes=0,default_geofence_m=150,branch_transfers_enabled=False);body.update(values)
        return self.ok(self.api('PUT','/settings/attendance',body))

    # ---------------- settings
    def test_settings_manager_only_logged_and_used_in_pdfs(self):
        own=self.hr()
        self.assertEqual(self.api('GET','/settings',token=own).status_code,403)
        self.assertEqual(self.api('PUT','/settings/company',{'name':'X'},own).status_code,403)
        saved=self.ok(self.api('PUT','/settings/company',{'name':'Grazetech Health Services','address':'12 Anna Salai, Chennai','contact':'+91 44 0000'}))
        self.assertEqual(saved['name'],'Grazetech Health Services')
        from app import branding
        self.assertEqual(branding.company_name(),'Grazetech Health Services');self.assertEqual(branding.letter_address(),'12 Anna Salai, Chennai')
        data=self.ok(self.api('GET','/settings'));self.assertEqual(data['company']['contact'],'+91 44 0000');self.assertEqual(data['history'][0]['key'],'company')
        history=self.execute('SELECT id FROM app_settings_history')[0][0]
        self.assertTrue(self.execute("SELECT 1 FROM audit_events WHERE action='SETTINGS_COMPANY_UPDATED' AND entity_id=%s",(history,)))
        with self.assertRaises(Exception):self.execute('DELETE FROM app_settings_history')

    def test_logo_upload_is_used_for_pdfs(self):
        bad=self.client.put('/api/v1/settings/logo',content=b'not an image',headers={**self.headers(),'Content-Type':'image/png'});self.assertEqual(bad.status_code,422)
        image=png();r=self.client.put('/api/v1/settings/logo',content=image,headers={**self.headers(),'Content-Type':'image/png'});self.assertEqual(r.status_code,200,r.text)
        from app import branding
        with open(branding.logo_path(),'rb') as fh:self.assertEqual(fh.read(),image)
        self.assertEqual(self.client.get('/api/v1/settings/logo',headers=self.headers()).content,image)
        self.ok(self.api('DELETE','/settings/logo'));self.assertTrue(branding.logo_path().endswith('grazetech-workforce-wordmark.png'))

    def test_leave_numbers_apply_from_a_year(self):
        year=self.today().year
        self.assertEqual(self.api('POST','/settings/leave',dict(from_year=year-1,cl=10,sl=6,el=12,el_carry_max=6)).status_code,422)
        self.ok(self.api('POST','/settings/leave',dict(from_year=year+1,cl=10,sl=8,el=15,el_carry_max=3)),201)
        get=lambda y:{b['kind']:b for b in self.ok(self.api('GET','/leave/me/balance',token=self.token,year=y))['balances']}
        now,nxt=get(year),get(year+1)
        self.assertEqual(float(now['CL']['total']),12.0);self.assertEqual(float(nxt['CL']['total']),10.0);self.assertEqual(float(nxt['SL']['total']),8.0)
        self.assertEqual(float(nxt['EL']['carried_forward']),3.0);self.assertEqual(float(nxt['EL']['total']),18.0)

    def test_punch_out_minimum_and_default_radius_from_settings(self):
        self.attendance(punch_out_min_minutes=5)
        row=self.punch();too_soon=self.post('/'+row['id']+'/punch-out',{"location":self.loc})
        self.assertEqual(too_soon.status_code,409);self.assertIn('5 minutes',too_soon.text)
        self.attendance(punch_out_min_minutes=0)
        self.assertEqual(self.post('/'+row['id']+'/punch-out',{"location":self.loc}).status_code,200)
        self.attendance(default_geofence_m=300)
        branch=self.ok(self.api('PUT','/branches/'+self.person['branch_id']+'/geofence',{'latitude':12.5,'longitude':77.5}))
        self.assertEqual(branch['geofence_m'],300)

    # ---------------- branch transfers
    def test_branch_transfer_keeps_history(self):
        today=self.today();target=self.branch('Vellore')
        body=dict(employee_id=self.person['id'],to_branch_id=target,effective_from=str(today),reason='Opening new site')
        self.assertEqual(self.api('POST','/branch-transfers',body).status_code,409)  # off by default
        self.assertEqual(self.api('POST','/branch-transfers',body,self.hr()).status_code,403)
        self.attendance(branch_transfers_enabled=True)
        self.assertEqual(self.api('POST','/branch-transfers',{**body,'effective_from':str(today-timedelta(days=1))}).status_code,422)
        old=self.person['branch_id']
        done=self.ok(self.api('POST','/branch-transfers',body),201);self.assertEqual(done['status'],'DONE');self.assertEqual(done['from_branch_id'],old)
        self.assertEqual(str(self.execute('SELECT branch_id FROM employees WHERE id=%s',(self.person['id'],))[0][0]),target)
        from app.db import database
        from app.correction_policy import branch_on
        with database() as conn:
            self.assertEqual(str(branch_on(conn,self.person['id'],today-timedelta(days=1))),old)
            self.assertEqual(str(branch_on(conn,self.person['id'],today)),target)
        back=self.ok(self.api('POST','/branch-transfers',{**body,'to_branch_id':old,'effective_from':str(today+timedelta(days=10))}),201)
        self.assertEqual(back['status'],'SCHEDULED');self.assertEqual(str(self.execute('SELECT branch_id FROM employees WHERE id=%s',(self.person['id'],))[0][0]),target)
        self.assertEqual(self.api('POST','/branch-transfers',{**body,'to_branch_id':old,'effective_from':str(today+timedelta(days=12))}).status_code,409)
        self.assertEqual(self.ok(self.api('POST','/branch-transfers/'+back['id']+'/cancel',{}))['status'],'CANCELLED')
        listed=self.ok(self.api('GET','/branch-transfers',employee_id=self.person['id']))
        self.assertEqual([r['status'] for r in listed['records']],['CANCELLED','DONE']);self.assertTrue(listed['enabled'])
        with self.assertRaises(Exception):self.execute('DELETE FROM branch_transfers')

    # ---------------- registers
    def test_registers_download_and_branch_scope(self):
        self.punch();month=self.today().strftime('%Y-%m')
        for kind in ('attendance','leave','late-absent','branch-summary'):
            r=self.client.get(f'/api/v1/registers/{kind}.xlsx',headers=self.headers(),params={'month':month})
            self.assertEqual(r.status_code,200,r.text);load_workbook(io.BytesIO(r.content))
        sheet=load_workbook(io.BytesIO(self.client.get('/api/v1/registers/attendance.xlsx',headers=self.headers(),params={'month':month}).content)).active
        names=[row[0].value for row in sheet.iter_rows(min_row=2)];self.assertIn(self.person['name'],names)
        self.assertIn('P',[c.value for c in next(r for r in sheet.iter_rows(min_row=2) if r[0].value==self.person['name'])])
        foreign=self.hr(self.branch('Elsewhere'))
        self.assertEqual(self.client.get('/api/v1/registers/attendance.xlsx',headers=self.headers(foreign),params={'month':month,'branch_id':self.person['branch_id']}).status_code,403)
        theirs=load_workbook(io.BytesIO(self.client.get('/api/v1/registers/attendance.xlsx',headers=self.headers(foreign),params={'month':month}).content)).active
        self.assertNotIn(self.person['name'],[row[0].value for row in theirs.iter_rows(min_row=2)])
        future=(self.today().replace(day=28)+timedelta(days=10)).strftime('%Y-%m')
        self.assertEqual(self.client.get('/api/v1/registers/leave.xlsx',headers=self.headers(),params={'month':future}).status_code,422)
        self.assertEqual(self.client.get('/api/v1/registers/leave.xlsx',headers=self.headers(self.token),params={'month':month}).status_code,403)

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class SalaryRunTests(unittest.TestCase):
    setUp=m8.Module8Tests.setUp;execute=m8.Module8Tests.execute;login=m8.Module8Tests.login;headers=m8.Module8Tests.headers
    branch=m8.Module8Tests.branch;create=m8.Module8Tests.create;post=m8.Module8Tests.post;get=m8.Module8Tests.get
    rate=m8.Module8Tests.rate;generate=m8.Module8Tests.generate;command=m8.Module8Tests.command;approved=m8.Module8Tests.approved

    def leave(self,kind,day):
        self.execute("INSERT INTO leave_requests(employee_id,branch_id,kind,start_date,end_date,days,status,request_key,fingerprint) VALUES(%s,%s,%s,%s,%s,1,'APPROVED',%s,'test')",(self.employee,self.a,kind,day,day,uuid4()))

    def test_paid_leave_and_lop_in_salary(self):
        self.rate();self.leave('CL',date(2026,2,2));self.leave('LOP',date(2026,2,3))
        from app.db import database
        from app.payroll_source import calculate
        with database() as conn:snap=calculate(conn,self.employee,date(2026,2,1))
        days={d['date']:d for d in snap['days']}
        self.assertEqual((days['2026-02-02']['state'],days['2026-02-02']['earnings']),('PAID_LEAVE','800.00'))
        self.assertEqual((days['2026-02-03']['state'],days['2026-02-03']['earnings']),('LEAVE','0.00'))
        self.assertEqual((snap['summary']['paid_leave_days'],snap['summary']['lop_days']),('1','1'))

    def test_salary_run_summary_and_payment_reference(self):
        row=self.approved()
        paid=self.command(row,'paid',confirm_payment=True,payment_reference='UTR 0042');self.assertEqual(paid.status_code,200,paid.text)
        data=self.get(period='2026-01-01',summary='true').json()
        item=next(r for r in data['records'] if r['employee_id']==self.employee)
        self.assertEqual((item['status'],item['payment_reference'],item['final_amount']),('PAID','UTR 0042','800.00'))
        self.assertEqual(data['totals']['paid'],1);self.assertNotIn('snapshot',item)
        self.assertEqual(self.get(token=self.ht,period='2026-01-01',summary='true').status_code,403)
        self.assertTrue(self.execute("SELECT 1 FROM notifications WHERE recipient_id=%s AND kind='PAYSLIP_AVAILABLE'",(self.employee,)))

if __name__=='__main__':unittest.main()
