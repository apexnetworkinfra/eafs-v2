"""Real PostgreSQL service collaboration integration and preservation tests."""
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from PIL import Image
from app.migrate import migrate
import test_identity as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL test URL required')
class TaskTests(unittest.TestCase):
    execute=fixtures.IdentityTests.execute
    login=fixtures.IdentityTests.login
    headers=fixtures.IdentityTests.headers
    create=fixtures.IdentityTests.create
    update=fixtures.IdentityTests.update

    branch=__import__('test_identity').IdentityTests.branch

    def setUp(self):
        fixtures.IdentityTests.setUp(self)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        env=patch.dict(os.environ,{'ATTENDANCE_MEDIA_ROOT':self.temp.name});env.start();self.addCleanup(env.stop)
        self.lead=self.create('lead@example.test');self.support=self.create('support@example.test')
        self.outsider=self.create('outsider@example.test')
        self.lead_token=self.login(self.lead['email'],self.password)
        self.support_token=self.login(self.support['email'],self.password)
        self.outsider_token=self.login(self.outsider['email'],self.password)
        self.body={'hospital_site':'Hospital A','customer_name':'Customer','customer_email':'customer@example.test',
          'issue':'Scanner fault','priority':'HIGH','assignment_date':'2026-10-21','photos_required':False,
          'lead_engineer':self.lead['id'],'supporting_engineers':[self.support['id']]}
        self.work={'work_performed':'Checked feed roller','findings':'Roller damaged','remarks':'Contacted supervisor'}

    def post(self,path,body=None,token=None,key=None):
        return self.client.post('/api/v1/tasks'+path,json=body or {},headers={**self.headers(token),'Idempotency-Key':str(key or uuid4())})

    def call(self,**changes):
        response=self.post('',{**self.body,**changes});self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def detail(self,call,token=None):
        return self.client.get('/api/v1/tasks/'+call['id'],headers=self.headers(token))

    def accept(self,call,token=None):
        response=self.post('/'+call['id']+'/accept',token=token or self.lead_token)
        self.assertEqual(response.status_code,200,response.text);return response.json()

    def photo(self,call,token=None,data=None,mime='image/jpeg'):
        if data is None:
            stream=io.BytesIO();Image.new('RGB',(64,64),'teal').save(stream,'JPEG');data=stream.getvalue()
        return self.client.post('/api/v1/tasks/'+call['id']+'/photos',content=data,
            headers={**self.headers(token or self.lead_token),'Content-Type':mime})

    def test_admin_creation_unique_ids_and_validation(self):
        first=self.call();second=self.call()
        self.assertNotEqual(first['id'],second['id']);self.assertNotEqual(first['call_number'],second['call_number'])
        self.assertEqual(first['original_assigner_id'],str(self.admin_id));self.assertEqual(first['status'],'OPEN')
        for changes in ({'customer_email':'invalid'},{'hospital_site':' '},{'priority':'INVALID'},
                        {'lead_engineer':str(self.admin_id)},{'supporting_engineers':[self.lead['id']]},
                        {'assignment_date':'invalid'},{'supporting_engineers':[self.support['id']]*2}):
            self.assertEqual(self.post('',{**self.body,**changes}).status_code,422)

    def test_employee_cannot_create_or_reassign_or_list_engineers(self):
        call=self.call()
        self.assertEqual(self.post('',self.body,self.lead_token).status_code,403)
        self.assertEqual(self.post('/'+call['id']+'/reassign',{'lead_engineer':self.support['id'],'reason':'Change'},self.lead_token).status_code,403)
        self.assertEqual(self.client.get('/api/v1/tasks/engineers',headers=self.headers(self.lead_token)).status_code,403)

    def test_engineer_directory_filters_active_employees(self):
        self.update(self.support,active=False)
        rows=self.client.get('/api/v1/tasks/engineers',headers=self.headers()).json()
        self.assertEqual({r['id'] for r in rows},{self.lead['id'],self.outsider['id']})
        self.assertEqual(self.post('',self.body).status_code,422)

    def test_independent_acceptance_lead_does_not_wait(self):
        call=self.call();accepted=self.accept(call)
        self.assertIsNotNone(accepted['accepted_at'])
        response=self.post('/'+call['id']+'/work',self.work,self.lead_token)
        self.assertEqual(response.status_code,201,response.text)
        detail=self.detail(call,self.support_token).json()
        support=next(a for a in detail['assignments'] if a['responsibility']=='SUPPORT')
        self.assertIsNone(support['accepted_at'])
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.support_token).status_code,409)
        self.accept(call,self.support_token)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.support_token).status_code,201)
        self.assertEqual(len(self.detail(call).json()['work_updates']),2)

    def test_unauthorized_call_and_photo_access(self):
        call=self.call()
        self.assertEqual(self.detail(call,self.outsider_token).status_code,404)
        for suffix in ('/accept','/work'):
            self.assertEqual(self.post('/'+call['id']+suffix,self.work if suffix=='/work' else {},self.outsider_token).status_code,404)
        self.assertEqual(self.client.get('/api/v1/tasks',headers=self.headers(self.outsider_token)).json(),[])
        self.assertEqual(self.client.get('/api/v1/tasks').status_code,401)

    def test_work_requires_own_acceptance(self):
        call=self.call()
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.lead_token).status_code,409)
        self.assertEqual(self.photo(call).status_code,409)
        self.assertEqual(self.post('/'+call['id']+'/accept',token=self.admin).status_code,403)

    def test_work_timestamps_identity_and_immutable_history(self):
        call=self.call();self.accept(call);before=self.execute('SELECT clock_timestamp()')[0][0]
        response=self.post('/'+call['id']+'/work',self.work,self.lead_token)
        self.assertEqual(response.status_code,201,response.text)
        row=response.json();self.assertEqual(row['engineer_name'],self.lead['name'])
        from datetime import datetime
        self.assertGreaterEqual(datetime.fromisoformat(row['created_at']),before)
        with self.assertRaises(psycopg.Error):self.execute("UPDATE work_updates SET remarks='Rewrite' WHERE id=%s",(row['id'],))
        with self.assertRaises(psycopg.Error):self.execute('DELETE FROM work_updates WHERE id=%s',(row['id'],))
        with self.assertRaises(psycopg.Error):self.execute("UPDATE task_events SET kind='Rewrite'")
        self.assertEqual(len(self.detail(call).json()['work_updates']),1)

    def test_photo_required_upload_private_endpoint_and_reuse_rejection(self):
        call=self.call(photos_required=True);self.accept(call)
        path='/'+call['id']+'/work'
        self.assertEqual(self.post(path,self.work,self.lead_token).status_code,422)
        upload=self.photo(call);self.assertEqual(upload.status_code,201,upload.text)
        self.assertNotIn('storage_key',upload.text)
        body={**self.work,'photo_ids':[upload.json()['id']]}
        self.assertEqual(self.post(path,body,self.lead_token).status_code,201)
        self.assertEqual(self.post(path,body,self.lead_token).status_code,422)
        photo=self.detail(call,self.support_token).json()['work_updates'][0]['photos'][0]
        url='/api/v1/tasks/'+call['id']+'/photos/'+photo['id']
        response=self.client.get(url,headers=self.headers(self.support_token))
        self.assertEqual(response.status_code,200);self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(Image.open(io.BytesIO(response.content)).format,'JPEG')
        self.assertEqual(self.client.get(url,headers=self.headers(self.outsider_token)).status_code,404)
        self.assertEqual(self.client.get(url).status_code,401)
        with self.assertRaises(psycopg.Error):self.execute('DELETE FROM media WHERE id=%s',(photo['id'],))

    def test_optional_photo_and_on_hold_photo_policy(self):
        call=self.call();self.accept(call)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.lead_token).status_code,201)
        required=self.call(photos_required=True);self.accept(required)
        hold={**self.work,'on_hold':True,'pending_issues':'Replace roller','on_hold_reason':'Awaiting replacement'}
        self.assertEqual(self.post('/'+required['id']+'/work',hold,self.lead_token).status_code,422)

    def test_invalid_oversize_empty_photos(self):
        call=self.call();self.accept(call)
        for data,mime,status in ((b'', 'image/jpeg',422),(b'bad','image/jpeg',422),(b'bad','text/plain',415),
                                 (b'a'*10485761,'image/jpeg',413)):
            self.assertEqual(self.photo(call,data=data,mime=mime).status_code,status)
        self.assertEqual(self.execute('SELECT count(*) FROM task_photo_uploads')[0][0],0)

    def test_photo_owner_and_call_validation(self):
        first=self.call();second=self.call();self.accept(first);self.accept(second);self.accept(first,self.support_token)
        upload=self.photo(first).json()['id']
        for call,token in ((second,self.lead_token),(first,self.support_token)):
            self.assertEqual(self.post('/'+call['id']+'/work',{**self.work,'photo_ids':[upload]},token).status_code,422)
        self.assertEqual(self.post('/'+first['id']+'/work',{**self.work,'photo_ids':[str(uuid4())]},self.lead_token).status_code,422)

    def test_on_hold_validation_remains_open_and_resume_history(self):
        call=self.call();self.accept(call);path='/'+call['id']+'/work'
        for body in ({**self.work,'on_hold':True},{**self.work,'on_hold':True,'pending_issues':'Replace'},
                     {**self.work,'work_performed':' '},{**self.work,'findings':' '}):
            self.assertEqual(self.post(path,body,self.lead_token).status_code,422)
        hold={**self.work,'on_hold':True,'pending_issues':'Replace roller','on_hold_reason':'Awaiting material'}
        self.assertEqual(self.post(path,hold,self.lead_token).json()['status'],'ON_HOLD')
        self.assertEqual(self.detail(call).json()['status'],'ON_HOLD')
        self.assertEqual(self.post(path,self.work,self.lead_token).json()['status'],'OPEN')
        self.assertEqual(self.detail(call).json()['work_updates'][0]['on_hold_reason'],'Awaiting material')

    def test_reassignment_preserves_call_work_photos_and_revokes_writes(self):
        call=self.call();self.accept(call)
        upload=self.photo(call).json()['id']
        self.assertEqual(self.post('/'+call['id']+'/work',{**self.work,'photo_ids':[upload]},self.lead_token).status_code,201)
        old=self.detail(call).json()
        result=self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'Next shift'})
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['call_number'],call['call_number'])
        new=self.detail(call,self.lead_token).json()
        self.assertEqual(new['work_updates'],old['work_updates']);self.assertEqual(new['original_assigner_id'],call['original_assigner_id'])
        self.assertEqual(sum(a['ended_at'] is not None for a in new['assignments']),2)
        for token in (self.lead_token,self.support_token):
            self.assertEqual(self.post('/'+call['id']+'/work',self.work,token).status_code,403)
            self.assertEqual(self.post('/'+call['id']+'/accept',token=token).status_code,403)
            self.assertEqual(self.photo(call,token).status_code,403)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.outsider_token).status_code,409)
        self.accept(call,self.outsider_token)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.outsider_token).status_code,201)
        self.assertEqual(len(self.detail(call,self.outsider_token).json()['work_updates']),2)
        photo=new['work_updates'][0]['photos'][0]['id']
        self.assertEqual(self.client.get('/api/v1/tasks/'+call['id']+'/photos/'+photo,headers=self.headers(self.lead_token)).status_code,200)
        with self.assertRaises(psycopg.Error):self.execute("UPDATE assignments SET ended_at=NULL WHERE id=%s",(old['assignments'][0]['id'],))

    def test_reassignment_new_support_acceptance_and_invalid_team_rollback(self):
        call=self.call();self.accept(call)
        bad=self.post('/'+call['id']+'/reassign',{'lead_engineer':str(self.admin_id),'reason':'Invalid'})
        self.assertEqual(bad.status_code,422)
        self.assertTrue(all(a['ended_at'] is None for a in self.detail(call).json()['assignments']))
        result=self.post('/'+call['id']+'/reassign',{'lead_engineer':self.lead['id'],'supporting_engineers':[self.outsider['id']],'reason':'New team'})
        self.assertEqual(result.status_code,200)
        active=[a for a in self.detail(call).json()['assignments'] if a['ended_at'] is None]
        self.assertTrue(all(a['accepted_at'] is None for a in active));self.assertEqual(len(active),2)

    def test_other_admin_reassign_retains_original_assigner(self):
        call=self.call();other=self.create('secondadmin@example.test','ADMIN');token=self.login(other['email'],self.password)
        result=self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'Shift'},token)
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.detail(call).json()['original_assigner_id'],str(self.admin_id))
        with self.assertRaises(psycopg.Error):self.execute('UPDATE service_calls SET original_assigner_id=%s WHERE id=%s',(other['id'],call['id']))

    def test_idempotency_create_work_reassign_and_conflict(self):
        key=uuid4();first=self.post('',self.body,key=key);second=self.post('',self.body,key=key)
        self.assertEqual(first.json(),second.json());self.assertEqual(self.execute('SELECT count(*) FROM service_calls')[0][0],1)
        self.assertEqual(self.post('',{**self.body,'issue':'Changed'},key=key).status_code,409)
        call=first.json();self.accept(call);path='/'+call['id']+'/work';key=uuid4()
        a=self.post(path,self.work,self.lead_token,key);b=self.post(path,self.work,self.lead_token,key)
        self.assertEqual(a.json(),b.json());self.assertEqual(self.execute('SELECT count(*) FROM work_updates')[0][0],1)
        body={'lead_engineer':self.outsider['id'],'reason':'Shift'};key=uuid4();path='/'+call['id']+'/reassign'
        self.assertEqual(self.post(path,body,key=key).json(),self.post(path,body,key=key).json())
        self.assertEqual(self.execute("SELECT count(*) FROM task_events WHERE kind='REASSIGNED'")[0][0],1)

    def test_duplicate_acceptance_and_concurrent_call_creation(self):
        call=self.call();first=self.accept(call);second=self.accept(call)
        self.assertEqual(first['accepted_at'],second['accepted_at'])
        self.assertEqual(self.execute("SELECT count(*) FROM task_events WHERE kind='ACCEPTED'")[0][0],1)
        key=uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.post('',self.body,key=key),range(2)))
        self.assertTrue(all(r.status_code==201 for r in results));self.assertEqual(results[0].json(),results[1].json())

    def test_database_guards_photo_acceptance_and_history(self):
        call=self.call(photos_required=True);assignment=self.detail(call).json()['assignments'][0]['id']
        sql="INSERT INTO work_updates(assignment_id,work_performed,findings) VALUES(%s,'Work','Findings')"
        with self.assertRaises(psycopg.Error):self.execute(sql,(assignment,))
        self.accept(call)
        lead_assignment=next(a['id'] for a in self.detail(call).json()['assignments'] if a['responsibility']=='LEAD')
        with self.assertRaises(psycopg.Error):self.execute(sql,(lead_assignment,))
        with self.assertRaises(psycopg.Error):self.execute('DELETE FROM assignments WHERE id=%s',(lead_assignment,))
        self.assertEqual(self.execute('SELECT count(*) FROM work_updates')[0][0],0)

    def test_exactly_one_lead_and_call_identity_database_guards(self):
        call=self.call()
        with self.assertRaises(psycopg.Error):
            self.execute("UPDATE assignments SET ended_at=clock_timestamp() WHERE call_id=%s AND responsibility='LEAD'",(call['id'],))
        with self.assertRaises(psycopg.Error):self.execute("UPDATE service_calls SET call_number='Changed' WHERE id=%s",(call['id'],))
        with self.assertRaises(psycopg.Error):self.execute('DELETE FROM service_calls WHERE id=%s',(call['id'],))

    def test_concurrent_reassignment_and_work_never_writes_ended_assignment(self):
        call=self.call();self.accept(call)
        with ThreadPoolExecutor(max_workers=2) as pool:
            work=pool.submit(self.post,'/'+call['id']+'/work',self.work,self.lead_token)
            reassigned=pool.submit(self.post,'/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'Shift'})
            self.assertIn(work.result().status_code,(201,403));self.assertEqual(reassigned.result().status_code,200)
        self.assertEqual(self.execute('''SELECT count(*) FROM work_updates w JOIN assignments a ON a.id=w.assignment_id
          WHERE a.ended_at IS NOT NULL AND w.created_at>a.ended_at''')[0][0],0)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.lead_token).status_code,403)

    def test_expired_and_mismatched_photos_are_rejected(self):
        call=self.call();assignment=self.accept(call)
        expired=self.execute('''INSERT INTO task_photo_uploads(assignment_id,uploader_id,storage_key,byte_size,expires_at)
          VALUES(%s,%s,'expired.jpg',20,clock_timestamp()-interval '1 second') RETURNING id''',(assignment['id'],self.lead['id']))[0][0]
        self.assertEqual(self.post('/'+call['id']+'/work',{**self.work,'photo_ids':[str(expired)]},self.lead_token).status_code,422)
        stream=io.BytesIO();Image.new('RGB',(16,16),'teal').save(stream,'PNG')
        self.assertEqual(self.photo(call,data=stream.getvalue(),mime='image/jpeg').status_code,422)
        self.assertEqual(self.photo(call,data=stream.getvalue(),mime='image/png').status_code,201)

    def test_task_session_expiry_and_client_timestamp_rejected(self):
        call=self.call();self.accept(call)
        self.assertEqual(self.post('/'+call['id']+'/work',{**self.work,'created_at':'2000-01-01T00:00:00Z'},self.lead_token).status_code,422)
        from app.security import digest
        self.execute("UPDATE auth_sessions SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE token_hash=%s",(digest(self.lead_token),))
        self.assertEqual(self.detail(call,self.lead_token).status_code,401)

    def test_inactive_expired_and_closed_call_rejections(self):
        call=self.call();self.accept(call);self.update(self.lead,active=False)
        self.assertEqual(self.post('/'+call['id']+'/work',self.work,self.lead_token).status_code,401)
        self.execute("UPDATE service_calls SET status='CLOSED' WHERE id=%s",(call['id'],))
        self.assertEqual(self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'Shift'}).status_code,409)
        self.assertEqual(self.post('/'+call['id']+'/accept',token=self.support_token).status_code,409)

    def test_upgrade_preserves_phase3_service_history(self):
        schema='tasklegacy_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        with psycopg.connect(url) as conn:
            for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('00[1-4]_*.sql')):
                conn.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            admin=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Admin','admin@legacy.test','retained','ADMIN') RETURNING id").fetchone()[0]
            engineer=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Engineer','engineer@legacy.test','retained','EMPLOYEE') RETURNING id").fetchone()[0]
            call=conn.execute("""INSERT INTO service_calls(original_assigner_id,hospital_site,customer_name,customer_email,issue,priority,assignment_date,photos_required)
              VALUES(%s,'Site','Customer','customer@legacy.test','Issue','HIGH',current_date,true) RETURNING id,call_number,created_at""",(admin,)).fetchone()
            assignment=conn.execute("INSERT INTO assignments(call_id,engineer_id,responsibility) VALUES(%s,%s,'LEAD') RETURNING id",(call[0],engineer)).fetchone()[0]
            work=conn.execute("INSERT INTO work_updates(assignment_id,work_performed,findings) VALUES(%s,'Legacy work','Legacy findings') RETURNING id,created_at",(assignment,)).fetchone()
            photo=conn.execute("INSERT INTO media(uploader_id,work_update_id,storage_key,mime_type,byte_size) VALUES(%s,%s,'legacy-private.jpg','image/jpeg',12) RETURNING id",(engineer,work[0])).fetchone()[0]
        with patch.dict(os.environ,{'DATABASE_URL':url}):migrate();migrate()
        with psycopg.connect(url) as conn:
            self.assertEqual(conn.execute('SELECT id,call_number,created_at FROM service_calls').fetchone(),call)
            self.assertEqual(conn.execute('SELECT id,created_at FROM work_updates').fetchone(),work)
            self.assertEqual(conn.execute('SELECT workflow_version,engineer_name FROM work_updates').fetchone(),(0,None))
            self.assertEqual(conn.execute('SELECT id,storage_key,task_upload_id FROM media').fetchone(),(photo,'legacy-private.jpg',None))
            self.assertEqual(conn.execute('SELECT count(*) FROM task_events').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT version FROM schema_migrations ORDER BY version').fetchall(),[(1,),(2,),(3,),(4,),(5,),(6,),(7,),(8,),(9,),(10,),(11,),(12,),(13,),(14,),(15,),(16,),(17,),(18,),(19,),(20,),(21,),(22,),(23,),(24,),(25,),(26,),(27,)])
