import io,os,unittest
from datetime import datetime,date,time,timedelta
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from pypdf import PdfReader
from openpyxl import load_workbook
import test_attendance as f
from app.attendance_policy import micros

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module4Tests(unittest.TestCase):
    setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
    create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
    post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch
    def get(self,path,token=None,**params):return self.client.get('/api/v1/attendance-management'+path,headers=self.headers(token),params=params)
    def today(self):return self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
    def manual(self,status='FULL_DAY',day=None,person=None,token=None):return self.client.post('/api/v1/attendance-management/manual',headers=self.headers(token),json={'employee_id':(person or self.person)['id'],'attendance_date':str(day or self.today()),'status':status})
    def legacy(self,day,hours=10,shift=None):
        start=datetime.combine(day,time(21),ZoneInfo('Asia/Kolkata'));end=start+timedelta(hours=hours,microseconds=123)
        id=self.execute("INSERT INTO attendance(employee_id,punched_in_at,punched_out_at,selfie_storage_key,in_lat,in_lon,out_lat,out_lon,capture_version,shift_start_at) VALUES(%s,%s,%s,'synthetic-private.jpg',1,2,3,4,0,%s) RETURNING id",(self.person['id'],start,end,shift))[0][0]
        return id
    def test_direct_punch_day_state_and_payable(self):
        row=self.punch();self.assertEqual(row['late_status'],'SHIFT_NOT_ASSIGNED');self.assertIsNone(row['payable_duration_microseconds'])
        closed=self.post('/'+row['id']+'/punch-out',{'location':self.loc});self.assertEqual(closed.status_code,200,closed.text)
        self.assertIsNotNone(closed.json()['working_duration_microseconds']);self.assertLessEqual(closed.json()['payable_duration_microseconds'],28800000000)
        state=self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token)).json();self.assertEqual(state['state'],'COMPLETED');self.assertEqual(state['today']['id'],row['id'])
        photo=self.photo().json();self.assertEqual(self.post('/punch-in',{'selfie_upload_id':photo['upload_id'],'location':self.loc}).status_code,409)
        self.assertEqual(self.post('/'+row['id']+'/punch-out',{'location':self.loc}).status_code,409)
    def test_duration_precision_cap_and_no_deductions(self):
        for i,hours in enumerate((3,4,7.5,8,10)):
            id=self.legacy(self.today()-timedelta(days=i+2),hours)
            row=self.client.get('/api/v1/attendance/'+str(id),headers=self.headers(self.token)).json()
            expected=int(hours*3600000000)+123;self.assertEqual(row['working_duration_microseconds'],expected);self.assertEqual(row['payable_duration_microseconds'],min(expected,28800000000))
            stored=self.execute('SELECT working_duration_microseconds,payable_duration_microseconds FROM attendance WHERE id=%s',(id,))[0];self.assertEqual(stored,(expected,min(expected,28800000000)))
    def test_shift_snapshot_not_fixed_cutoff(self):
        now=self.execute('SELECT clock_timestamp()')[0][0];day=self.today()
        self.execute('INSERT INTO attendance_shift_assignments(employee_id,attendance_date,starts_at,label) VALUES(%s,%s,%s,%s)',(self.person['id'],day,now+timedelta(hours=1),'Assigned later shift'))
        row=self.punch();self.assertEqual(row['late_status'],'ON_TIME')
        self.execute('UPDATE attendance_shift_assignments SET starts_at=%s WHERE employee_id=%s',(now-timedelta(hours=1),self.person['id']))
        r=self.client.get('/api/v1/attendance/'+row['id'],headers=self.headers(self.token));self.assertEqual(r.json()['late_status'],'ON_TIME') # immutable event snapshot
    def test_late_and_no_shift_absence_not_guessed(self):
        now=self.execute('SELECT clock_timestamp()')[0][0];self.execute('INSERT INTO attendance_shift_assignments(employee_id,attendance_date,starts_at) VALUES(%s,%s,%s)',(self.person['id'],self.today(),now-timedelta(minutes=15)))
        row=self.punch();self.assertEqual(row['late_status'],'LATE');k=self.get('/daily').json()['summary'];self.assertEqual(k['late'],1)
        other=self.create('other@example.test');past=self.today()-timedelta(days=2)
        summary=self.get('/daily',day=past).json()['summary'];self.assertEqual(summary['absent'],0)
        self.execute('INSERT INTO attendance_shift_assignments(employee_id,attendance_date,starts_at) VALUES(%s,%s,%s)',(other['id'],past,datetime.combine(past,time(10),ZoneInfo('Asia/Kolkata'))))
        self.assertEqual(self.get('/daily',day=past).json()['summary']['absent'],1)
    def test_overnight_calendar_and_known_days(self):
        day=self.today()-timedelta(days=1);self.legacy(day)
        result=self.get('/calendar',self.token,year=day.year,month=day.month).json()['days'];record=next(x for x in result if x['date']==str(day));self.assertEqual(record['state'],'COMPLETED');self.assertEqual(record['payable_duration_microseconds'],28800000000)
        future=self.today()+timedelta(days=1);rows=self.get('/calendar',self.token,year=future.year,month=future.month).json()['days'];self.assertEqual(next(x for x in rows if x['date']==str(future))['state'],'WEEKLY_OFF' if future.weekday()==6 else 'NO_ATTENDANCE')
        self.execute("INSERT INTO attendance_day_rules(branch_id,attendance_date,kind,label) VALUES(%s,%s,'HOLIDAY','Configured holiday')",(self.person['branch_id'],future))
        rows=self.get('/calendar',self.token,year=future.year,month=future.month).json()['days'];self.assertEqual(next(x for x in rows if x['date']==str(future))['state'],'HOLIDAY')
    def test_manual_values_no_fake_times_and_audit(self):
        for n,(status,pay) in enumerate((('FULL_DAY',28800000000),('HALF_DAY',14400000000),('LEAVE',0))):
            day=self.today()-timedelta(days=n);r=self.manual(status,day);self.assertEqual(r.status_code,201,r.text);self.assertEqual(r.json()['payable_duration_microseconds'],pay)
            rows=self.get('/daily',day=day).json()['records'];row=next(x for x in rows if x['employee_id']==self.person['id']);self.assertIsNone(row['punched_in_at']);self.assertIsNone(row['working_duration_microseconds']);self.assertEqual(row['payable_duration_microseconds'],pay)
        old=r.json();body={'status':'FULL_DAY','reason':'Authorized correction','expected_updated_at':old['updated_at'],'confirm':True}
        r=self.client.put('/api/v1/attendance-management/manual/'+old['id'],headers=self.headers(),json=body);self.assertEqual(r.status_code,200,r.text)
        history=self.get('/manual/'+old['id']+'/history').json();self.assertEqual(len(history),2);self.assertEqual(history[1]['previous_value']['status'],'LEAVE')
        self.assertEqual(self.client.put('/api/v1/attendance-management/manual/'+old['id'],headers=self.headers(),json=body).status_code,409)
        import psycopg
        with self.assertRaises(psycopg.errors.RaiseException):self.execute('DELETE FROM attendance_manual_history WHERE manual_id=%s',(old['id'],))
    def test_conflicts_do_not_overwrite(self):
        row=self.punch();self.assertEqual(self.manual().status_code,409);self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],1)
        past=self.today()-timedelta(days=2);r=self.manual(day=past);self.assertEqual(r.status_code,201,r.text);self.assertEqual(self.manual(day=past).status_code,409)
    def test_concurrent_manual_and_punch_one_wins(self):
        uploaded=self.photo().json()['upload_id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(self.manual),pool.submit(self.post,'/punch-in',{'selfie_upload_id':uploaded,'location':self.loc})];codes=sorted(f.result().status_code for f in futures)
        self.assertEqual(codes,[201,409]);self.assertEqual(self.execute('SELECT (SELECT count(*) FROM attendance)+(SELECT count(*) FROM attendance_manual)')[0][0],1)
    def test_scope_and_export_authorization(self):
        self.manual();other_branch=self.branch('South');other=self.create('south@example.test',branch_id=other_branch);self.manual(person=other)
        hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.person['branch_id']);token=self.login(hr['email'],self.password)
        self.assertEqual(self.get('/daily',token,branch_id=other_branch).status_code,403)
        rows=self.get('/daily',token).json()['records'];self.assertEqual({r['employee_id'] for r in rows},{self.person['id']})
        self.assertEqual(self.get('/calendar',token,year=self.today().year,month=self.today().month,employee_id=other['id']).status_code,404)
        self.assertEqual(self.manual(token=self.token).status_code,403);self.assertEqual(self.manual(person=other,token=token).status_code,404)
        params={'start':self.today(),'end':self.today(),'format':'xlsx'}
        self.assertEqual(self.get('/export',self.token,**params).status_code,403)
        self.assertEqual(self.get('/export',token,branch_id=other_branch,**params).status_code,403)
        self.assertEqual(self.get('/export',token,employee_id=other['id'],**params).status_code,404)
        self.assertEqual(self.get('/calendar',self.token,year=self.today().year,month=self.today().month,employee_id=other['id']).status_code,403)
    def test_pdf_xlsx_no_identity_leaks_and_formula_safe(self):
        self.execute("UPDATE employees SET name='=SYNTHETIC()' WHERE id=%s",(self.person['id'],));self.manual()
        params={'start':self.today(),'end':self.today(),'detailed':True}
        pdf=self.get('/export',format='pdf',**params);self.assertEqual(pdf.status_code,200,pdf.text[:100] if pdf.status_code!=200 else '')
        text=''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages);self.assertIn('FULL_DAY',text);self.assertIn('08:00:00',text);self.assertNotIn('aadhaar',text.lower())
        xlsx=self.get('/export',format='xlsx',**params);self.assertEqual(xlsx.status_code,200);sheet=load_workbook(io.BytesIO(xlsx.content)).active;self.assertEqual(sheet['A2'].data_type,'s');self.assertEqual(sheet['A2'].value,'=SYNTHETIC()');self.assertEqual(sheet['I2'].value,28800000000)
    def test_archived_counts_and_historical_branch_snapshot(self):
        row=self.punch();self.post('/'+row['id']+'/punch-out',{'location':self.loc});original=self.person['branch_id'];new=self.branch('New branch')
        self.execute('UPDATE employees SET branch_id=%s,active=false WHERE id=%s',(new,self.person['id']))
        self.assertEqual(self.get('/daily').json()['summary']['total_employees'],0)
        hr=self.create('oldhr@example.test','LOCATION_ADMIN',branch_id=original);token=self.login(hr['email'],self.password)
        rows=self.get('/daily',token,include_inactive=True).json()['records'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['branch_id'],original)
        self.assertEqual(self.client.get('/api/v1/attendance/'+row['id'],headers=self.headers(token)).status_code,200)

    def test_event_timezone_snapshot_and_monthly_summary(self):
        row=self.punch();self.post('/'+row['id']+'/punch-out',{'location':self.loc});day=self.today()
        self.execute("UPDATE branches SET attendance_timezone='America/New_York' WHERE id=%s",(self.person['branch_id'],))
        data=self.get('/daily',day=day).json()['records'][0];self.assertEqual(data['timezone'],'Asia/Kolkata')
        result=self.get('/calendar',self.token,year=day.year,month=day.month).json()
        self.assertEqual(result['summary']['present_days'],1);self.assertNotIn('total_employees',result['summary'])
