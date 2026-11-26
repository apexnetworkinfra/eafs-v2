"""Isolated real PostgreSQL scheduling validation."""
import os,unittest
from datetime import date,time,timedelta
from uuid import uuid4
import test_attendance as f
from fastapi import HTTPException
from app.scheduling_rules import local_instant

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module5Tests(unittest.TestCase):
    setUp=f.AttendanceTests.setUp;execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
    create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
    post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch
    day=date(2027,1,4)
    def request(self,path,body=None,token=None,method='POST',key=None,**params):
        headers=self.headers(token)
        if key:headers['Idempotency-Key']=str(key)
        return self.client.request(method,'/api/v1/shifts'+path,headers=headers,json=body,params=params)
    def definition(self,**changes):
        body=dict(name='Day shift '+uuid4().hex[:8],start_time='09:00',end_time='17:00');body.update(changes)
        r=self.request('/definitions',body);self.assertEqual(r.status_code,201,r.text);return r.json()
    def assignment(self,definition=None,**changes):
        body=dict(employee_ids=[self.person['id']],attendance_date=str(self.day),definition_id=(definition or self.definition())['id']);body.update(changes)
        return self.request('/assignments',body,key=uuid4())
    def test_assignment_idempotency_and_history(self):
        d=self.definition();body=dict(employee_ids=[self.person['id']],attendance_date=str(self.day),definition_id=d['id']);key=uuid4()
        a=self.request('/assignments',body,key=key);self.assertEqual(a.status_code,201,a.text)
        self.assertEqual(a.json(),self.request('/assignments',body,key=key).json())
        self.assertEqual(self.assignment(d).status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_shift_assignments')[0][0],1)
        self.assertEqual(self.execute('SELECT count(*) FROM shift_notification_events')[0][0],1)
        self.assertGreater(self.execute('SELECT count(*) FROM scheduling_history')[0][0],0)
    def test_revision_replacement_and_cancellation(self):
        d=self.definition();a=self.assignment(d).json()['assignments'][0]
        r=self.assignment(d,confirm_replacement=True,reason='Revised roster',expected_revisions={self.person['id']:a['revision']});self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(self.assignment(d,confirm_replacement=True,reason='Stale edit',expected_revisions={self.person['id']:1}).status_code,409)
        row=r.json()['assignments'][0];r=self.request('/assignments/'+row['id']+'/cancel',dict(expected_revision=row['revision'],confirm=True,reason='Canceled by administrator'));self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['active'])
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_shift_assignments')[0][0],1)
    def test_sunday_requires_explicit_override(self):
        d=self.definition();sunday=self.day+timedelta(days=6)
        self.assertEqual(self.assignment(d,attendance_date=str(sunday)).status_code,409)
        self.assertEqual(self.assignment(d,attendance_date=str(sunday),work_off_override=True).status_code,422)
        r=self.assignment(d,attendance_date=str(sunday),work_off_override=True,reason='Authorized Sunday coverage');self.assertEqual(r.status_code,201,r.text)
    def test_holiday_conflict_rolls_back(self):
        self.assertEqual(self.assignment().status_code,201)
        r=self.request('/holidays',dict(name='Holiday',holiday_date=str(self.day),branch_id=self.person['branch_id']));self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(self.execute('SELECT count(*) FROM scheduled_holidays')[0][0],0)
    def test_holiday_and_weekly_policy(self):
        r=self.request('/holidays',dict(name='Branch holiday',holiday_date=str(self.day),branch_id=self.person['branch_id']));self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(self.assignment().status_code,409)
        r=self.request('/weekly-offs',dict(branch_id=self.person['branch_id'],weekdays=[1],effective_from=str(self.day)));self.assertEqual(r.status_code,201,r.text)
        r=self.assignment(attendance_date=str(self.day+timedelta(days=1)));self.assertEqual(r.status_code,409,r.text)
    def test_employee_cannot_manage_or_read_other_schedule(self):
        self.assertEqual(self.request('/definitions',dict(name='Unauthorized',start_time='09:00',end_time='17:00'),self.token).status_code,403)
        other=self.create('other@test.example')
        r=self.request('/schedule',token=self.token,method='GET',start=str(self.day),end=str(self.day),employee_id=other['id']);self.assertIn(r.status_code,(403,404),r.text)
    def test_hr_own_branch_and_company_rules(self):
        hr=self.create('hr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);token=self.login(hr['email'],self.password)
        other=self.branch('Other branch')
        r=self.request('/definitions',dict(name='Own shift',start_time='09:00',end_time='17:00'),token);self.assertEqual(r.status_code,201,r.text);self.assertEqual(r.json()['branch_id'],hr['branch_id'])
        r=self.request('/definitions',dict(name='Other shift',start_time='09:00',end_time='17:00',branch_id=other),token);self.assertEqual(r.status_code,403,r.text)
        d=self.definition();r=self.request('/definitions/'+d['id']+'/status',dict(active=False,expected_revision=1,confirm=True,reason='Unauthorized company edit'),token);self.assertEqual(r.status_code,403,r.text)
    def test_disabled_employee_and_bulk_atomicity(self):
        other=self.create('inactive@test.example');self.assertEqual(self.update(other,active=False).status_code,200)
        r=self.assignment(employee_ids=[self.person['id'],other['id']]);self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_shift_assignments')[0][0],0)
    def test_overnight_and_dst(self):
        d=self.definition(start_time='22:00',end_time='06:00',overnight=True);r=self.assignment(d);self.assertEqual(r.status_code,201,r.text)
        row=self.execute('SELECT ends_at-starts_at FROM attendance_shift_assignments')[0][0];self.assertEqual(row,timedelta(hours=8))
        with self.assertRaises(HTTPException):local_instant(date(2026,3,8),time(2,30),'America/New_York')
        with self.assertRaises(HTTPException):local_instant(date(2026,11,1),time(1,30),'America/New_York')
        self.assertEqual(local_instant(date(2026,11,1),time(1,30),'America/New_York',1)-local_instant(date(2026,11,1),time(1,30),'America/New_York',0),timedelta(hours=1))
    def test_employee_sync_cursor_and_cancel_event(self):
        baseline=self.request('/me/sync',token=self.token,method='GET',cursor=-1);self.assertEqual(baseline.status_code,200,baseline.text)
        self.assertEqual(self.assignment().status_code,201)
        events=self.request('/me/events',token=self.token,method='GET',after=0);self.assertEqual(events.status_code,200,events.text)
        self.assertEqual(self.execute('SELECT count(*) FROM shift_notification_events WHERE employee_id=%s',(self.person['id'],))[0][0],1)
    def test_definition_edit_preserves_assigned_snapshot(self):
        d=self.definition();self.assertEqual(self.assignment(d).status_code,201)
        before=self.execute('SELECT starts_at,ends_at,label FROM attendance_shift_assignments')
        body=dict(name='Changed definition',start_time='10:00',end_time='18:00',expected_revision=1,confirm=True,reason='New template')
        r=self.request('/definitions/'+d['id'],body,method='PUT');self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(before,self.execute('SELECT starts_at,ends_at,label FROM attendance_shift_assignments'))
    def test_audit_is_immutable(self):
        self.assignment()
        import psycopg
        with self.assertRaises(psycopg.errors.RaiseException):self.execute('DELETE FROM scheduling_history')
        with self.assertRaises(psycopg.errors.RaiseException):self.execute('DELETE FROM shift_notification_events')

    def test_attendance_snapshot_survives_roster_replacement(self):
        today=self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
        d=self.definition(start_time='00:00',end_time='23:59')
        r=self.assignment(d,attendance_date=str(today),work_off_override=True,reason='Authorized coverage');self.assertEqual(r.status_code,201,r.text)
        a=r.json()['assignments'][0];attendance=self.punch();self.assertEqual(attendance['late_status'],'LATE')
        before=self.execute('SELECT punched_in_at,shift_start_at,shift_end_at FROM attendance')
        later=self.definition(start_time='23:59',end_time='00:00',overnight=True)
        r=self.assignment(later,attendance_date=str(today),work_off_override=True,confirm_replacement=True,reason='Authorized roster revision',expected_revisions={self.person['id']:a['revision']});self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(before,self.execute('SELECT punched_in_at,shift_start_at,shift_end_at FROM attendance'))
        self.assertEqual(self.client.get('/api/v1/attendance/'+attendance['id'],headers=self.headers(self.token)).json()['late_status'],'LATE')
        r=self.post('/'+attendance['id']+'/punch-out',{'location':self.loc});self.assertEqual(r.status_code,200,r.text)
        self.assertLessEqual(r.json()['payable_duration_microseconds'],28800000000)
    def test_work_on_holiday_keeps_actual_attendance(self):
        today=self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
        r=self.request('/holidays',dict(name='Authorized holiday',holiday_date=str(today),branch_id=self.person['branch_id']));self.assertEqual(r.status_code,201,r.text)
        row=self.punch();self.assertEqual(row['late_status'],'SHIFT_NOT_ASSIGNED')
        r=self.post('/'+row['id']+'/punch-out',{'location':self.loc});self.assertEqual(r.status_code,200,r.text)
        summary=self.client.get('/api/v1/attendance-management/daily',headers=self.headers(),params={'day':str(today)}).json()
        record=next(x for x in summary['records'] if x['employee_id']==self.person['id']);self.assertEqual(record['state'],'COMPLETED');self.assertEqual(record['day_off']['kind'],'HOLIDAY')
    def test_hr_cannot_read_other_branch_schedule(self):
        hr=self.create('scopehr@test.example',role='LOCATION_ADMIN',branch_id=self.person['branch_id']);token=self.login(hr['email'],self.password)
        otherbranch=self.branch('Private branch');other=self.create('private@test.example',branch_id=otherbranch)
        r=self.request('/schedule',token=token,method='GET',start=str(self.day),end=str(self.day),branch_id=otherbranch);self.assertEqual(r.status_code,403,r.text)
        r=self.request('/schedule',token=token,method='GET',start=str(self.day),end=str(self.day),employee_id=other['id']);self.assertEqual(r.status_code,404,r.text)

    def test_after_midnight_uses_overnight_shift_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import patch
        today=self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0];yesterday=today-timedelta(days=1)
        d=self.definition(start_time='22:00',end_time='06:00',overnight=True)
        r=self.assignment(d,attendance_date=str(yesterday),work_off_override=True,reason='Authorized night coverage');self.assertEqual(r.status_code,201,r.text)
        stamp=datetime.combine(today,time(0,30),ZoneInfo('Asia/Kolkata'))
        with patch('app.attendance_management.server_clock',return_value=stamp):
            monitor=self.client.get('/api/v1/attendance-management/daily',headers=self.headers(),params={'day':str(yesterday)}).json()
            self.assertNotEqual(next(x for x in monitor['records'] if x['employee_id']==self.person['id'])['state'],'ABSENT')
        with patch('app.attendance.server_clock',return_value=stamp):
            row=self.punch();self.assertEqual(row['attendance_date'],str(yesterday));self.assertEqual(row['late_status'],'LATE')
            closed=self.post('/'+row['id']+'/punch-out',{'location':self.loc});self.assertEqual(closed.status_code,200,closed.text)
            current=self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token)).json();self.assertEqual(current['state'],'COMPLETED');self.assertEqual(current['server_date'],str(today))
            photo=self.photo().json();self.assertEqual(self.post('/punch-in',{'selfie_upload_id':photo['upload_id'],'location':self.loc}).status_code,409)

    def test_overlapping_overnight_and_next_day_rejected(self):
        night=self.definition(start_time='22:00',end_time='06:00',overnight=True)
        self.assertEqual(self.assignment(night).status_code,201)
        morning=self.definition(start_time='05:00',end_time='10:00')
        r=self.assignment(morning,attendance_date=str(self.day+timedelta(days=1)));self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_shift_assignments')[0][0],1)
