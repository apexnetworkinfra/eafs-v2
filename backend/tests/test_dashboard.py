import os,unittest
from datetime import datetime,timedelta,time
from zoneinfo import ZoneInfo
from uuid import uuid4
from pathlib import Path
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from app.migrate import migrate
import test_tasks as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class DashboardTests(unittest.TestCase):
    execute=fixtures.TaskTests.execute;login=fixtures.TaskTests.login;headers=fixtures.TaskTests.headers
    create=fixtures.TaskTests.create;update=fixtures.TaskTests.update;post=fixtures.TaskTests.post
    call=fixtures.TaskTests.call;accept=fixtures.TaskTests.accept

    branch=__import__('test_identity').IdentityTests.branch

    def setUp(self):
        fixtures.TaskTests.setUp(self)
        env=patch.dict(os.environ,{'DASHBOARD_TIMEZONE':'Asia/Kolkata','ATTENDANCE_LATE_AFTER':'09:00'});env.start();self.addCleanup(env.stop)
        self.today=datetime.now(ZoneInfo('Asia/Kolkata')).date()-timedelta(days=1) # Completed day, independent of test clock.
        self.execute("UPDATE branches SET name='North' WHERE id=%s",(self.lead['branch_id'],))
        self.execute("UPDATE employees SET branch_id=%s WHERE id=%s",(self.branch('South'),self.outsider['id']))
        self.execute("UPDATE employees SET created_at=now()-interval '2 years'")
        self.execute("UPDATE employees SET home_branch='North' WHERE id IN (%s,%s)",(self.lead['id'],self.support['id']))
        self.execute("UPDATE employees SET home_branch='South' WHERE id=%s",(self.outsider['id'],))

    def get(self,endpoint,token=None,**params):
        if endpoint=='attendance':params.setdefault('end',self.today)
        response=self.client.get('/api/v1/admin/dashboard/'+endpoint,headers=self.headers(token),params=params)
        return response

    def punch(self,person,hour=8,minute=0,report='none',closed=False,day=None):
        stamp=datetime.combine(day or self.today,time(hour,minute),ZoneInfo('Asia/Kolkata'))
        start=datetime.combine(day or self.today,time(9),ZoneInfo('Asia/Kolkata'))
        row=self.execute("""INSERT INTO attendance(employee_id,punched_in_at,selfie_storage_key,in_lat,in_lon,capture_version,shift_start_at)
          VALUES(%s,%s,%s,1,2,0,%s) RETURNING id""",(person['id'],stamp,uuid4().hex+'.jpg',start))[0][0]
        if report!='none':
            counts={k:0 for k in ('scanning','record_shifting','refilling','merging','supporting_work','quality_check','bookmark')} if report=='complete' else {}
            self.execute("""INSERT INTO duty_reports(attendance_id,hospital_branch,employee_name,assigned_work,activity_counts,ip_files,ip_pages,op_files,op_pages,form_schema_version)
              VALUES(%s,'Reported hospital','Employee','Scanning',%s,0,0,0,0,'legacy-v0')""",(row,Jsonb(counts)))
        if closed:self.execute('UPDATE attendance SET punched_out_at=%s,out_lat=1,out_lon=2 WHERE id=%s',(stamp+timedelta(minutes=40),row))
        return row

    def test_admin_only_and_no_private_media_in_response(self):
        for endpoint in ('filters','attendance','tasks'):
            self.assertEqual(self.get(endpoint,self.lead_token).status_code,403)
            self.assertEqual(self.client.get('/api/v1/admin/dashboard/'+endpoint).status_code,401)
            response=self.get(endpoint);self.assertEqual(response.status_code,200,response.text)
            self.assertNotIn('storage_key',response.text);self.assertNotIn('password',response.text)
            self.assertEqual(response.headers['cache-control'],'no-store')

    def test_real_empty_roster_and_empty_tasks(self):
        self.execute("UPDATE employees SET active=false WHERE role='EMPLOYEE'")
        response=self.get('attendance');self.assertEqual(response.status_code,200,response.text)
        result=response.json();self.assertEqual(result['kpis']['total_employees'],0);self.assertIsNone(result['kpis']['attendance_percentage'])
        tasks=self.get('tasks').json();self.assertEqual(tasks['kpis']['total'],0);self.assertTrue(all(r['completed']==0 for r in tasks['completion_trend']))

    def test_attendance_first_punch_dedup_late_report_and_branch(self):
        self.punch(self.lead,8,50,'complete',True);self.punch(self.lead,10)
        self.punch(self.support,9,1,'incomplete')
        response=self.get('attendance',start=self.today,end=self.today);self.assertEqual(response.status_code,200,response.text)
        k=response.json()['kpis']
        self.assertEqual((k['total_employees'],k['present'],k['absent'],k['late'],k['on_duty']),(3,2,0,1,2))
        self.assertEqual(k['attendance_percentage'],66.7);self.assertEqual(k['pending_reports'],0);self.assertEqual(k['incomplete_reports'],1)
        self.assertEqual(self.get('attendance',start=self.today,end=self.today,branch='North').json()['kpis']['attendance_percentage'],100.0)
        self.assertEqual(self.get('attendance',start=self.today,end=self.today,branch='South').json()['kpis']['present'],0)

    def test_nine_am_boundary_and_cross_midnight_on_duty(self):
        self.punch(self.lead,9,0);self.punch(self.support,23,0,day=self.today-timedelta(days=1))
        k=self.get('attendance',start=self.today,end=self.today).json()['kpis']
        self.assertEqual(k['late'],0);self.assertEqual(k['present'],1);self.assertEqual(k['on_duty'],2)

    def test_search_literal_pagination_and_unassigned_branch(self):
        self.punch(self.lead);self.punch(self.support)
        self.execute("UPDATE employees SET name='North specialist',home_branch=NULL,branch_id=NULL WHERE id=%s",(self.lead['id'],))
        result=self.get('attendance',q='specialist',branch='__UNASSIGNED__').json()
        self.assertEqual(len(result['records']),1);self.assertEqual(result['kpis']['total_employees'],1)
        self.assertEqual(self.get('attendance',q='%').json()['records'],[])
        response=self.get('attendance',limit=1).json();self.assertEqual(len(response['records']),1);self.assertTrue(response['has_more'])
        self.assertEqual(len(self.get('attendance',limit=1,offset=1).json()['records']),1)

    def test_date_range_timezone_and_grouping(self):
        self.punch(self.lead,8,day=self.today-timedelta(days=2))
        for group in ('day','week','month'):
            response=self.get('attendance',start=self.today-timedelta(days=6),end=self.today,granularity=group)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(sum(r['present'] for r in response.json()['series']),1)
        for params in ({'start':self.today,'end':self.today-timedelta(days=1)}, {'start':self.today-timedelta(days=366)},
                       {'end':self.today+timedelta(days=2)},{'granularity':'bad'},{'limit':51}):
            self.assertEqual(self.get('attendance',**params).status_code,422)

    def test_task_status_workload_due_date_and_approvals(self):
        common={'assignment_date':str(self.today-timedelta(days=2))}
        opened=self.call(**common,due_date=str(self.today-timedelta(days=1)))
        active=self.call(**common);self.accept(active)
        held=self.call(**common);self.accept(held)
        self.assertEqual(self.post('/'+held['id']+'/work',{**self.work,'on_hold':True,'pending_issues':'Pending','on_hold_reason':'Supervisor contacted'},self.lead_token).status_code,201)
        def report(call):
            self.accept(call)
            r=self.post('/'+call['id']+'/reports',{'work_performed':'Work','findings':'Found','resolution_status':'COMPLETED','resolution':'Fixed'},self.lead_token)
            self.assertEqual(r.status_code,201,r.text);return r.json()
        pending=self.call(**common);report(pending)
        completed=self.call(**common,due_date=str(self.today-timedelta(days=1)));r=report(completed)
        self.assertEqual(self.post('/'+completed['id']+'/reports/'+r['id']+'/review',{'decision':'APPROVED'}).status_code,200)
        rework=self.call(**common);r=report(rework)
        self.assertEqual(self.post('/'+rework['id']+'/reports/'+r['id']+'/review',{'decision':'REJECTED','remarks':'Recheck'}).status_code,200)
        result=self.get('tasks');self.assertEqual(result.status_code,200,result.text);data=result.json();k=data['kpis']
        self.assertEqual((k['total'],k['open'],k['in_progress'],k['on_hold'],k['completed'],k['pending_approval'],k['rework'],k['overdue']),(6,1,1,1,1,1,1,1))
        self.assertEqual(k['my_pending_approvals'],1);self.assertEqual(sum(r['completed'] for r in data['completion_trend']),1)
        self.assertEqual(len(data['approvals']),1);self.assertEqual(data['workload'][0]['assigned'],5)
        self.assertEqual(data['hospitals'][0]['total'],6);self.assertTrue(data['recent'])
        self.assertEqual(self.execute('SELECT count(*) FROM delivery_jobs')[0][0],1) # Queued, never processed/sent.

    def test_other_admin_approval_visibility_and_filters(self):
        call=self.call();self.accept(call)
        r=self.post('/'+call['id']+'/reports',{'work_performed':'Work','findings':'Found','resolution_status':'COMPLETED','resolution':'Fixed'},self.lead_token)
        self.assertEqual(r.status_code,201)
        other=self.create('otheradmin@example.test','LOCATION_ADMIN',branch_id=self.lead['branch_id']);token=self.login(other['email'],self.password)
        k=self.get('tasks',token).json()['kpis'];self.assertEqual(k['pending_approval'],1);self.assertEqual(k['my_pending_approvals'],0)
        self.assertEqual(self.get('tasks',branch="' OR true --").json()['kpis']['total'],0)
        self.assertEqual(set(self.get('filters').json()['branches']),{'North','South','Hospital A'})

    def test_optional_dimensions_and_legacy_update_preservation(self):
        updated=self.update(self.lead,name='Renamed');self.assertEqual(updated.status_code,200);self.assertEqual(updated.json()['home_branch'],'North')
        body={**self.body,'assignment_date':str(self.today),'due_date':str(self.today-timedelta(days=1))}
        self.assertEqual(self.post('',body).status_code,422)
        self.assertIsNone(self.call()['due_date'])

    def test_inactive_admin_rejected_and_configuration_errors_safe(self):
        other=self.create('fallbackadmin@example.test','ADMIN')
        token=self.login(other['email'],self.password)
        self.assertEqual(self.update(other,active=False).status_code,200)
        self.assertEqual(self.get('attendance',token).status_code,401)
        token=self.admin
        with patch.dict(os.environ,{'DASHBOARD_TIMEZONE':'Invalid/Zone'}):self.assertEqual(self.get('tasks',token).status_code,503)

    def test_upgrade_seven_preserves_six_data(self):
        schema='dashupgrade_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as c:c.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as c:
            for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('00[1-6]_*.sql')):c.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            row=c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Retained','retained@example.test','preserved','EMPLOYEE') RETURNING id,created_at").fetchone()
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as c:
            self.assertEqual(c.execute('SELECT id,created_at FROM employees').fetchone(),row)
            self.assertIsNone(c.execute('SELECT home_branch FROM employees').fetchone()[0])
            self.assertEqual(c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],17)
