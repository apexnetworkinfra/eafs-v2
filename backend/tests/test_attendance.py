from migration_assertions import attendance_snapshot
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.migrate import migrate
import test_identity as identity_fixtures

@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"),"Real PostgreSQL test URL required")
class AttendanceTests(unittest.TestCase):
    execute=identity_fixtures.IdentityTests.execute
    login=identity_fixtures.IdentityTests.login
    headers=identity_fixtures.IdentityTests.headers
    create=identity_fixtures.IdentityTests.create
    update=identity_fixtures.IdentityTests.update

    branch=__import__('test_identity').IdentityTests.branch

    def setUp(self):
        identity_fixtures.IdentityTests.setUp(self)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ,{"ATTENDANCE_MEDIA_ROOT":self.temp.name});env.start();self.addCleanup(env.stop)
        self.person=self.create();self.token=self.login(self.person["email"],self.password)
        self.loc={"latitude":12.5,"longitude":77.5,"accuracy_m":10.0,"age_ms":1000,"precision":"PRECISE"}
        self.duty={"hospital_branch":"Test branch","assigned_work":"Record scanning","activity_counts":{key:0 for key in
            ("scanning","record_shifting","refilling","merging","supporting_work","quality_check","bookmark")},
            "other_counts":{"Additional record type":2},"ip_files":1,"ip_pages":10,"op_files":0,"op_pages":0,"remarks":"Done"}

    def post(self,path,body,key=None,token=None):
        return self.client.post('/api/v1/attendance'+path,json=body,
            headers={**self.headers(token or self.token),"Idempotency-Key":str(key or uuid4())})

    def photo(self,token=None,key=None,data=None,mime="image/jpeg"):
        if data is None:
            stream=io.BytesIO();Image.new("RGB",(64,64),"blue").save(stream,"JPEG");data=stream.getvalue()
        return self.client.post('/api/v1/attendance/selfies',content=data,
            headers={**self.headers(token or self.token),"Idempotency-Key":str(key or uuid4()),"Content-Type":mime})

    def punch(self):
        photo=self.photo();self.assertEqual(photo.status_code,201,photo.text)
        response=self.post('/punch-in',{"selfie_upload_id":photo.json()['upload_id'],"location":self.loc})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def report(self,row):
        """Historical fixture only: production POST is retired. Keep old history tests."""
        with psycopg.connect(self.url) as conn:
            stamp=conn.execute('SELECT clock_timestamp()').fetchone()[0]
            report=conn.execute("""INSERT INTO duty_reports(attendance_id,hospital_branch,employee_name,assigned_work,activity_counts,
              other_counts,ip_files,ip_pages,op_files,op_pages,remarks,submitted_at,form_schema_version)
              VALUES(%s,%s,%s,%s,%s,%s,1,10,0,0,'Done',%s,'pdf-v1-provisional') RETURNING id""",
              (row['id'],self.duty['hospital_branch'],self.person['name'],self.duty['assigned_work'],Jsonb(self.duty['activity_counts']),Jsonb(self.duty['other_counts']),stamp)).fetchone()[0]
            command=uuid4()
            conn.execute("""INSERT INTO attendance_commands(id,actor_id,operation,operation_key,request_hash,status,response)
              VALUES(%s,%s,'DUTY_REPORT',%s,'historical-fixture',201,'{}')""",(command,self.person['id'],uuid4()))
            conn.execute("""INSERT INTO attendance_events(attendance_id,actor_id,kind,occurred_at,report_id,command_id)
              VALUES(%s,%s,'DUTY_REPORT_SUBMITTED',%s,%s,%s)""",(row['id'],self.person['id'],stamp,report,command))

    def test_full_workflow_server_time_and_events(self):
        before=self.execute('SELECT clock_timestamp()')[0][0]
        row=self.punch();self.assertEqual(row['state'],'OPEN')
        closed=self.post('/'+row['id']+'/punch-out',{"location":self.loc})
        self.assertEqual(closed.status_code,200,closed.text);self.assertEqual(closed.json()['state'],'CLOSED')
        after=self.execute('SELECT clock_timestamp()')[0][0]
        stamps=self.execute('SELECT punched_in_at,punched_out_at FROM attendance WHERE id=%s',(row['id'],))[0]
        self.assertTrue(before<=stamps[0]<=stamps[1]<=after)
        events=self.client.get('/api/v1/attendance/'+row['id']+'/events',headers=self.headers(self.token)).json()
        self.assertEqual([e['kind'] for e in events],['PUNCH_IN','PUNCH_OUT'])
        self.assertEqual(self.execute('SELECT count(*) FROM duty_reports')[0][0],0)
        self.assertAlmostEqual(closed.json()['working_duration_seconds'],(stamps[1]-stamps[0]).total_seconds(),places=6)
        self.assertEqual(self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token)).json()['state'],'COMPLETED')
        summary=self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token)).json()
        self.assertEqual(summary['today']['id'],row['id'])
        self.assertEqual(summary['today']['state'],'CLOSED')
        self.assertIsNone(summary['attendance'])


    def test_today_summary_is_read_only_and_role_protected(self):
        response=self.client.get('/api/v1/attendance/me/current',headers=self.headers(self.token))
        self.assertEqual(response.status_code,200)
        data=response.json()
        self.assertEqual(data['state'],'NOT_PUNCHED_IN')
        self.assertIsNone(data['today'])
        self.assertEqual(data['timezone'],'Asia/Kolkata')
        self.assertIn('server_date',data)
        self.assertIn('server_time',data)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],0)
        self.assertEqual(self.client.get('/api/v1/attendance/me/current',headers=self.headers()).status_code,403)
        self.assertEqual(self.client.get('/api/v1/attendance/me/current').status_code,401)

    def test_duplicate_punch_in(self):
        self.punch();photo=self.photo().json()
        self.assertEqual(self.post('/punch-in',{"selfie_upload_id":photo['upload_id'],"location":self.loc}).status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],1)

    def test_missing_selfie_rejected(self):
        self.assertEqual(self.post('/punch-in',{"location":self.loc}).status_code,422)
        self.assertEqual(self.post('/punch-in',{"selfie_upload_id":str(uuid4()),"location":self.loc}).status_code,422)
        self.assertEqual(self.photo(data=b'').status_code,422)

    def test_location_validation_and_no_client_time(self):
        photo=self.photo().json()
        for change in ({"latitude":91},{"longitude":181},{"age_ms":30001},{"accuracy_m":-1},{"precision":"UNKNOWN"}):
            loc={**self.loc,**change}
            self.assertEqual(self.post('/punch-in',{"selfie_upload_id":photo['upload_id'],"location":loc}).status_code,422)
        self.assertEqual(self.post('/punch-in',{"selfie_upload_id":photo['upload_id']}).status_code,422)
        self.assertEqual(self.post('/punch-in',{"selfie_upload_id":photo['upload_id'],"location":self.loc,"punched_in_at":"2000-01-01"}).status_code,422)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],0)

    def test_direct_punch_out_without_report_keeps_event_gate(self):
        row=self.punch()
        with self.assertRaisesRegex(psycopg.Error,'Punch Out event required'):
            self.execute('UPDATE attendance SET punched_out_at=clock_timestamp(),out_lat=%s,out_lon=%s,out_location=%s WHERE id=%s',
                (self.loc['latitude'],self.loc['longitude'],Jsonb(self.loc),row['id']))
        response=self.post('/'+row['id']+'/punch-out',{'location':self.loc})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.execute('SELECT count(*) FROM duty_reports')[0][0],0)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_events')[0][0],2)

    def test_new_duty_submission_retired_but_history_readable(self):
        row=self.punch();path='/'+row['id']+'/duty-report'
        self.assertEqual(self.post(path,self.duty).status_code,410)
        self.assertEqual(self.execute('SELECT count(*) FROM duty_reports')[0][0],0)
        self.report(row)
        before=self.client.get('/api/v1/attendance'+path,headers=self.headers(self.token))
        self.assertEqual(before.status_code,200)
        self.assertEqual(before.json()['employee_name'],self.person['name'])
        self.assertEqual(self.post('/'+row['id']+'/punch-out',{'location':self.loc}).status_code,200)
        after=self.client.get('/api/v1/attendance'+path,headers=self.headers(self.token))
        self.assertEqual(before.json(),after.json())

    def test_duplicate_punch_out(self):
        row=self.punch();path='/'+row['id']+'/punch-out'
        self.assertEqual(self.post(path,{'location':self.loc}).status_code,200)
        self.assertEqual(self.post(path,{'location':self.loc}).status_code,409)

    def test_idempotent_retry_and_key_conflict(self):
        photo=self.photo().json();key=uuid4();body={'selfie_upload_id':photo['upload_id'],'location':self.loc}
        first=self.post('/punch-in',body,key);second=self.post('/punch-in',body,key)
        self.assertEqual(first.status_code,201);self.assertEqual(first.json(),second.json())
        self.assertEqual(self.post('/punch-in',{**body,'location':{**self.loc,'latitude':1}},key).status_code,409)
        row=first.json()
        key3=uuid4();path='/'+row['id']+'/punch-out'
        self.assertEqual(self.post(path,{'location':self.loc},key3).json(),self.post(path,{'location':self.loc},key3).json())
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_events')[0][0],2)

    def test_history_and_private_photo_permissions(self):
        row=self.punch();self.report(row)
        other=self.create('other@example.test');other_token=self.login(other['email'],self.password)
        for suffix in ('','/selfie','/events','/duty-report'):
            path='/api/v1/attendance/'+row['id']+suffix
            self.assertEqual(self.client.get(path,headers=self.headers(other_token)).status_code,404)
            self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.get('/api/v1/attendance/me/history',headers=self.headers(other_token)).json(),[])
        own=self.client.get('/api/v1/attendance/me/history',headers=self.headers(self.token))
        self.assertEqual(len(own.json()),1);self.assertNotIn('storage_key',own.text)
        image=self.client.get('/api/v1/attendance/'+row['id']+'/selfie',headers=self.headers(self.token))
        self.assertEqual(image.status_code,200);self.assertEqual(image.headers['cache-control'],'no-store')
        with Image.open(io.BytesIO(image.content)) as normalized:self.assertEqual(len(normalized.getexif()),0)

    def test_admin_monitoring_and_employee_denied(self):
        row=self.punch();self.report(row)
        path='/api/v1/attendance/admin/records'
        self.assertEqual(self.client.get(path,headers=self.headers(self.token)).status_code,403)
        self.assertEqual(len(self.client.get(path,headers=self.headers()).json()),1)
        self.assertEqual(self.client.get(path+'?state=REPORT_PENDING',headers=self.headers()).json(),[])
        self.assertEqual(self.client.get(path+'?since=2026-01-01T00:00:00',headers=self.headers()).status_code,422)
        self.assertEqual(self.client.get('/api/v1/attendance/'+row['id']+'/duty-report',headers=self.headers()).status_code,200)
        self.assertEqual(self.post('/punch-in',{'selfie_upload_id':str(uuid4()),'location':self.loc},token=self.admin).status_code,403)

    def test_image_validation_and_owner(self):
        self.assertEqual(self.photo(data=b'not an image').status_code,415)
        self.assertEqual(self.photo(mime='text/plain').status_code,415)
        self.assertEqual(self.photo(data=b'x'*(10*1024*1024+1)).status_code,413)
        other=self.create('photo@example.test');token=self.login(other['email'],self.password);photo=self.photo(token=token).json()
        self.assertEqual(self.post('/punch-in',{'selfie_upload_id':photo['upload_id'],'location':self.loc}).status_code,422)

    def test_upload_idempotency_and_reuse(self):
        key=uuid4();one=self.photo(key=key);two=self.photo(key=key);self.assertEqual(one.json(),two.json())
        row=self.post('/punch-in',{'selfie_upload_id':one.json()['upload_id'],'location':self.loc}).json();self.report(row)
        self.post('/'+row['id']+'/punch-out',{'location':self.loc})
        self.assertEqual(self.post('/punch-in',{'selfie_upload_id':one.json()['upload_id'],'location':self.loc}).status_code,409)

    def test_history_immutable(self):
        row=self.punch();self.report(row)
        for sql in ('DELETE FROM attendance WHERE id=%s','UPDATE attendance SET in_lat=0 WHERE id=%s',
                    'DELETE FROM duty_reports WHERE attendance_id=%s','UPDATE attendance_events SET occurred_at=now() WHERE attendance_id=%s'):
            with self.assertRaises(psycopg.Error):self.execute(sql,(row['id'],))

    def test_missing_event_cannot_commit(self):
        photo=self.photo().json()
        with self.assertRaises(psycopg.Error):
            self.execute('''INSERT INTO attendance(employee_id,selfie_storage_key,selfie_upload_id,in_lat,in_lon,in_location)
              SELECT employee_id,storage_key,id,12.5,77.5,%s FROM attendance_selfie_uploads WHERE id=%s''',(Jsonb(self.loc),photo['upload_id']))
        self.assertEqual(self.execute('SELECT count(*) FROM attendance')[0][0],0)

    def test_concurrent_punch_in(self):
        photos=[self.photo().json()['upload_id'] for _ in range(2)]
        def punch(photo):
            with TestClient(app) as client:
                return client.post('/api/v1/attendance/punch-in',json={'selfie_upload_id':photo,'location':self.loc},headers={**self.headers(self.token),'Idempotency-Key':str(uuid4())}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:statuses=list(pool.map(punch,photos))
        self.assertEqual(sorted(statuses),[201,409])

    def test_resolve_committed_and_cancel_uncommitted(self):
        photo=self.photo().json();key=uuid4();body={'selfie_upload_id':photo['upload_id'],'location':self.loc}
        result=self.post('/punch-in',body,key)
        request={'operation':'PUNCH_IN','key':str(key),'body':body}
        resolved=self.post('/operations/resolve',request)
        self.assertTrue(resolved.json()['committed']);self.assertEqual(resolved.json()['result']['id'],result.json()['id'])
        cancel_key=uuid4();cancel={**request,'key':str(cancel_key)}
        self.assertFalse(self.post('/operations/resolve',cancel).json()['committed'])
        self.assertEqual(self.post('/punch-in',body,cancel_key).status_code,409)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_events')[0][0],1)

    def test_concurrent_punch_out_without_reports(self):
        row=self.punch()
        def send(pair):
            path,body=pair
            with TestClient(app) as client:
                return client.post('/api/v1/attendance'+path,json=body,headers={**self.headers(self.token),'Idempotency-Key':str(uuid4())}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(send,[('/'+row['id']+'/duty-report',self.duty)]*2))
        self.assertEqual(sorted(statuses),[410,410])
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(send,[('/'+row['id']+'/punch-out',{'location':self.loc})]*2))
        self.assertEqual(sorted(statuses),[200,409])
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_events')[0][0],2)

    def test_storage_failure_rolls_back_upload(self):
        with patch('app.attendance.os.open',side_effect=OSError('private path')):
            response=self.photo()
        self.assertEqual(response.status_code,503)
        self.assertNotIn('private path',response.text)
        self.assertEqual(self.execute('SELECT count(*) FROM attendance_selfie_uploads')[0][0],0)

    def test_revoked_employee_cannot_punch(self):
        photo=self.photo().json();self.assertEqual(self.update(self.person,active=False).status_code,200)
        self.assertEqual(self.post('/punch-in',{'selfie_upload_id':photo['upload_id'],'location':self.loc}).status_code,401)

    def test_upgrade_preserves_legacy_attendance(self):
        schema='legacy_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:conn.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as conn:
            for name in ('001_initial.sql','002_identity.sql'):
                conn.execute((Path(__file__).resolve().parents[1]/'migrations'/name).read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            employee=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Legacy','legacy@example.test','retained','EMPLOYEE') RETURNING id").fetchone()[0]
            old=conn.execute("INSERT INTO attendance(employee_id,selfie_storage_key,in_lat,in_lon) VALUES(%s,'legacy-photo.jpg',1,2) RETURNING id,punched_in_at",(employee,)).fetchone()
            report=conn.execute("""INSERT INTO duty_reports(attendance_id,hospital_branch,employee_name,assigned_work,activity_counts,ip_files,ip_pages,op_files,op_pages)
             VALUES(%s,'Old branch','Legacy name','Old work','{}',0,0,0,0) RETURNING id,submitted_at""",(old[0],)).fetchone()
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as conn:
            record=conn.execute('SELECT id,punched_in_at,selfie_storage_key,capture_version FROM attendance').fetchone()
            self.assertEqual(record,(old[0],old[1],'legacy-photo.jpg',0))
            self.assertEqual(conn.execute('SELECT count(*) FROM attendance_events').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT id,submitted_at,employee_name,form_schema_version FROM duty_reports').fetchone(),(report[0],report[1],'Legacy name','legacy-v0'))

    def test_upgrade_eight_to_nine_preserves_records_and_other_guards(self):
        schema='upgrade_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as conn:
            for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('00[1-8]_*.sql')):
                conn.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            employee=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('History','history@example.test','retained','EMPLOYEE') RETURNING id").fetchone()[0]
            attendance=conn.execute("INSERT INTO attendance(employee_id,selfie_storage_key,in_lat,in_lon,capture_version) VALUES(%s,'retained.jpg',1,2,0) RETURNING id",(employee,)).fetchone()[0]
            conn.execute("INSERT INTO duty_reports(attendance_id,hospital_branch,employee_name,assigned_work,activity_counts,ip_files,ip_pages,op_files,op_pages,form_schema_version) VALUES(%s,'Old','History','Retained','{}',0,0,0,0,'legacy-v0')",(attendance,))
            original_columns,before=attendance_snapshot(conn)
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as conn:
            self.assertEqual(before,attendance_snapshot(conn,original_columns)[1])
            self.assertEqual(conn.execute("SELECT administratively_closed FROM attendance").fetchall(),[(False,)])
            names={r[0] for r in conn.execute("SELECT tgname FROM pg_trigger WHERE tgrelid='attendance'::regclass AND NOT tgisinternal")}
            self.assertNotIn('attendance_duty_gate',names)
            self.assertIn('protect_attendance_history',names)
            self.assertIn('attendance_capture_consistency',names)
            self.assertEqual(conn.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],26)
