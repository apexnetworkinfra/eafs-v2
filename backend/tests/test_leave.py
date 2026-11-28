"""Step 6 leave requests against a real PostgreSQL; isolated random schemas only."""
import os,unittest
from datetime import date,timedelta
from uuid import uuid4
import test_attendance as f

def monday(day):return day+timedelta(days=(7-day.weekday())%7)

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class LeaveTests(unittest.TestCase):
    setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
    create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch

    def today(self):return self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
    def future(self):return monday(date(self.today().year+1,3,1))  # a future Monday well inside one year
    def call(self,path='',body=None,token=None,method='POST',key=None,**params):
        return self.client.request(method,'/api/v1/leave'+path,headers={**self.headers(token),'Idempotency-Key':str(key or uuid4())},json=body,params=params)
    def apply(self,kind='CL',start=None,end=None,half='NONE',key=None,token=None):
        start=start or self.future();end=end or start
        return self.call('/requests',dict(kind=kind,start_date=str(start),end_date=str(end),half=half,reason='Family function'),token or self.token,key=key)
    def ok(self,response,code=200):
        self.assertEqual(response.status_code,code,response.text);return response.json()
    def balance(self,kind='CL',year=None):
        data=self.ok(self.call('/me/balance',token=self.token,method='GET',year=year or self.future().year))
        return next(b for b in data['balances'] if b['kind']==kind)
    def holiday(self,day,branch=None):
        self.execute('INSERT INTO scheduled_holidays(name,holiday_date,branch_id,updated_by) VALUES(%s,%s,%s,%s)',('Test holiday',day,branch,self.admin_id))

    def test_days_skip_sundays_and_branch_holidays_and_half_day(self):
        start=self.future()  # Monday .. next Monday = 8 calendar days, one Sunday
        self.holiday(start+timedelta(days=2),self.person['branch_id'])
        self.holiday(start+timedelta(days=3),self.branch('Elsewhere'))  # other branch: still a working day
        row=self.ok(self.apply(start=start,end=start+timedelta(days=7)),201)
        self.assertEqual(float(row['days']),6.0)
        half=self.ok(self.apply(start=start+timedelta(days=14),half='FIRST'),201);self.assertEqual(float(half['days']),0.5)
        self.assertEqual(self.apply(start=start+timedelta(days=20),end=start+timedelta(days=21),half='FIRST').status_code,422)
        self.assertEqual(self.apply(start=start+timedelta(days=6)).status_code,422)  # a Sunday only
        b=self.balance();self.assertEqual(float(b['pending']),6.5);self.assertEqual(float(b['available']),5.5)

    def test_overlap_and_over_balance_rejected(self):
        start=self.future();self.ok(self.apply(start=start,end=start+timedelta(days=1)),201)
        clash=self.apply(kind='EL',start=start+timedelta(days=1),end=start+timedelta(days=2))
        self.assertEqual(clash.status_code,422);self.assertIn('overlap',clash.json()['detail'])
        big=self.apply(start=start+timedelta(days=7),end=start+timedelta(days=7+14))  # 13 working days > 10 available
        self.assertEqual(big.status_code,422);self.assertIn('Not enough',big.json()['detail'])
        self.assertEqual(self.execute('SELECT count(*) FROM leave_requests')[0][0],1)

    def test_backdating_rules(self):
        today=self.today()
        self.assertEqual(self.apply(kind='CL',start=today-timedelta(days=1)).status_code,422)
        self.assertEqual(self.apply(kind='EL',start=today-timedelta(days=1)).status_code,422)
        self.assertEqual(self.apply(kind='SL',start=today-timedelta(days=8)).status_code,422)
        day=today-timedelta(days=3)
        if day.weekday()==6:day-=timedelta(days=1)
        self.ok(self.apply(kind='SL',start=day),201)

    def test_approval_permissions_and_reject_note(self):
        row=self.ok(self.apply(),201)
        self.assertEqual(self.call('/requests/'+row['id']+'/approve',{},self.token).status_code,403)
        other=self.create('otherhr@test.example',role='LOCATION_ADMIN',branch_id=self.branch('Other branch'));foreign=self.login(other['email'],self.password)
        self.assertEqual(self.call('/requests/'+row['id']+'/approve',{},foreign).status_code,404)
        self.assertEqual(self.call('/requests/'+row['id']+'/reject',{'note':''}).status_code,422)
        hr=self.create('hr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);own=self.login(hr['email'],self.password)
        listed=self.ok(self.call('/requests',token=own,method='GET',status='PENDING'));self.assertEqual(listed['pending_count'],1)
        self.assertEqual(float(listed['records'][0]['balance_after']),11.0)
        rejected=self.ok(self.call('/requests/'+row['id']+'/reject',{'note':'Busy week'},own))
        self.assertEqual(rejected['status'],'REJECTED');self.assertEqual(rejected['decision_note'],'Busy week')
        self.assertEqual(self.call('/requests/'+row['id']+'/approve',{}).status_code,409)
        kinds=self.execute("SELECT kind FROM notifications WHERE reference_id=%s ORDER BY seq",(row['id'],))
        self.assertIn(('LEAVE_SUBMITTED',),kinds);self.assertIn(('LEAVE_REJECTED',),kinds)
        inbox=self.ok(self.client.get('/api/v1/notifications',headers=self.headers(self.token)))
        self.assertTrue(any('rejected' in n['message'] for n in inbox['records']))

    def test_approved_leave_shows_on_leave_and_cancel_restores_balance(self):
        day=self.today()-timedelta(days=2)
        if day.weekday()==6:day-=timedelta(days=1)
        row=self.ok(self.apply(kind='SL',start=day),201)
        approved=self.ok(self.call('/requests/'+row['id']+'/approve',{'note':'Get well soon'}));self.assertEqual(approved['status'],'APPROVED')
        self.assertEqual(float(self.balance('SL',day.year)['used']),1.0)
        daily=self.ok(self.client.get('/api/v1/attendance-management/daily',headers=self.headers(),params={'day':str(day)}))
        mine=next(r for r in daily['records'] if r['employee_id']==self.person['id'])
        self.assertEqual(mine['day_status'],'ON_LEAVE');self.assertEqual(mine['leave']['kind'],'SL');self.assertEqual(daily['summary']['leave'],1)
        self.assertEqual(self.call('/requests/'+row['id']+'/cancel',{},self.token).status_code,409)  # employees cancel pending only
        self.ok(self.call('/requests/'+row['id']+'/cancel',{'note':'Came to work'}))
        self.assertEqual(float(self.balance('SL',day.year)['used']),0.0)
        events=self.ok(self.call('/requests/'+row['id'],method='GET'))['events']
        self.assertEqual([e['kind'] for e in events],['SUBMITTED','APPROVED','CANCELLED'])
        with self.assertRaises(Exception):self.execute('UPDATE leave_request_events SET note=%s',('x',))

    def test_employee_cancels_own_pending(self):
        row=self.ok(self.apply(),201)
        self.assertEqual(self.ok(self.call('/requests/'+row['id']+'/cancel',{},self.token))['status'],'CANCELLED')
        self.assertEqual(float(self.balance()['pending']),0.0)

    def test_idempotent_submit_returns_same_request(self):
        key=uuid4();a=self.apply(key=key);b=self.apply(key=key)
        self.assertEqual(a.status_code,201);self.assertEqual(b.status_code,201);self.assertEqual(a.json(),b.json())
        self.assertEqual(self.apply(kind='EL',key=key).status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM leave_requests')[0][0],1)

    def test_manager_adjustment_and_calendar(self):
        year=self.future().year
        body=dict(employee_id=self.person['id'],year=year,kind='EL',days=3,reason='Carry forward from last year')
        hr=self.create('hr2@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);own=self.login(hr['email'],self.password)
        self.assertEqual(self.call('/adjustments',body,own).status_code,403)
        before=float(self.balance('EL')['total'])
        self.ok(self.call('/adjustments',body),201);self.assertEqual(float(self.balance('EL')['total']),before+3)
        self.assertEqual(self.call('/adjustments',{**body,'days':-30}).status_code,422)
        row=self.ok(self.apply(kind='EL'),201)
        cal=self.ok(self.call('/calendar',method='GET',month=self.future().strftime('%Y-%m')))
        self.assertEqual([r['id'] for r in cal['records']],[row['id']])


    def test_lop_has_no_balance_and_over_balance_points_to_lop(self):
        start=self.future()
        big=self.apply(start=start,end=start+timedelta(days=14))  # 13 working days > 12 CL
        self.assertEqual(big.status_code,422);self.assertIn('Loss of Pay',big.json()['detail'])
        row=self.ok(self.apply(kind='LOP',start=start,end=start+timedelta(days=14)),201);self.assertEqual(float(row['days']),13.0)
        self.assertNotIn('balance_after',row);self.assertEqual(float(self.balance()['available']),12.0)
        self.ok(self.call('/requests/'+row['id']+'/approve',{}))
        data=self.ok(self.call('/me/balance',token=self.token,method='GET',year=start.year))
        self.assertEqual(float(next(b for b in data['balances'] if b['kind']=='LOP')['used']),13.0)

    def test_el_carry_forward_capped_at_six(self):
        year=self.today().year;el=lambda y:self.balance('EL',y)
        self.assertEqual(float(el(year+1)['carried_forward']),min(6.0,float(el(year)['available'])))
        left=float(el(year)['available'])
        self.ok(self.call('/adjustments',dict(employee_id=self.person['id'],year=year,kind='EL',days=2-left,reason='Lapsed days')),201)
        nxt=el(year+1);self.assertEqual(float(nxt['carried_forward']),2.0);self.assertEqual(float(nxt['total']),14.0)

    def test_hr_leave_needs_manager_and_manager_leave_is_auto_approved(self):
        hr=self.create('hrleave@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);own=self.login(hr['email'],self.password)
        row=self.ok(self.apply(token=own),201);self.assertEqual(row['status'],'PENDING')
        self.assertEqual(self.call('/requests/'+row['id']+'/approve',{},own).status_code,403)
        kinds=self.execute("SELECT e.role FROM notifications n JOIN employees e ON e.id=n.recipient_id WHERE n.reference_id=%s",(row['id'],))
        self.assertEqual(kinds,[('MANAGER',)])
        self.assertEqual(self.ok(self.call('/requests/'+row['id']+'/approve',{}))['status'],'APPROVED')
        self.assertTrue(self.execute("SELECT 1 FROM notifications WHERE reference_id=%s AND recipient_id=%s AND kind='LEAVE_APPROVED'",(row['id'],hr['id'])))
        mine=self.ok(self.apply(kind='EL',start=self.future()+timedelta(days=7),token=self.admin),201)
        self.assertEqual(mine['status'],'APPROVED')
        events=self.ok(self.call('/requests/'+mine['id'],method='GET'))['events']
        self.assertEqual([e['kind'] for e in events],['SUBMITTED','APPROVED'])
        self.assertTrue(self.execute("SELECT 1 FROM audit_events WHERE action='LEAVE_AUTO_APPROVED' AND entity_id=%s",(mine['id'],)))
        self.assertEqual(self.ok(self.call('/requests/'+mine['id']+'/cancel',{},self.admin))['status'],'CANCELLED')

class LeavePayTests(unittest.TestCase):
    """Approved CL/SL/EL is paid; half-day leave tops up a worked day to at most 8 h."""
    def test_paid_leave_day(self):
        from app.payroll_calculation import calculate_day
        full=calculate_day(state='PAID_LEAVE',rate='800',paid_leave_us=28800000000)
        self.assertEqual((full['category'],full['earnings'],full['payable_hours']),('LEAVE','800.00','8'))
        half=calculate_day(state='PAID_LEAVE',rate='800',paid_leave_us=14400000000);self.assertEqual(half['earnings'],'400.00')
        worked=calculate_day(state='COMPLETED',rate='800',payable_us=5*3600000000);self.assertEqual(worked['earnings'],'500.00')  # punches decide pay
        unpaid=calculate_day(state='LEAVE',rate='800');self.assertEqual(unpaid['earnings'],'0.00')  # LOP

if __name__=='__main__':unittest.main()
