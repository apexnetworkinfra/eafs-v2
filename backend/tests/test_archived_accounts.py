"""Focused archive/filter/migration checks; run only in the separate test database."""
import os,unittest,io,json
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from app.migrate import migrate
from app.security import digest
from migration_assertions import attendance_snapshot
import test_identity as identity
import test_attendance as attendance

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class ArchivedAccountTests(unittest.TestCase):
    execute=identity.IdentityTests.execute;login=identity.IdentityTests.login;headers=identity.IdentityTests.headers
    branch=identity.IdentityTests.branch;create=identity.IdentityTests.create;update=identity.IdentityTests.update
    def setUp(self):identity.IdentityTests.setUp(self)
    def test_active_filter_excludes_inactive_preserves_history_directory(self):
        inactive=self.create('inactive@example.test');active=self.create('active@example.test')
        self.assertEqual(self.update(inactive,active=False).status_code,200)
        path='/api/v1/employees';params={'active_only':True}
        rows=self.client.get(path,headers=self.headers(),params=params).json()
        self.assertNotIn(inactive['id'],{r['id'] for r in rows});self.assertIn(active['id'],{r['id'] for r in rows})
        self.assertIn(inactive['id'],{r['id'] for r in self.client.get(path,headers=self.headers(),params={'active_only':False}).json()})
        self.assertEqual(self.client.get(path,headers=self.headers(),params={'active_only':True,'q':'inactive'}).json(),[])
        first=self.client.get(path,headers=self.headers(),params={**params,'limit':1}).json();next_page=self.client.get(path,headers=self.headers(),params={**params,'limit':1,'offset':1}).json()
        self.assertEqual(len(first),1);self.assertEqual(len(next_page),1);self.assertNotEqual(first[0]['id'],next_page[0]['id'])
    def test_hr_active_filter_remains_branch_scoped(self):
        a=self.branch('A');b=self.branch('B');own=self.create('own@example.test',branch_id=a);foreign=self.create('foreign@example.test',branch_id=b)
        hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=a);token=self.login(hr['email'],self.password)
        self.update(own,active=False)
        response=self.client.get('/api/v1/employees',headers=self.headers(token),params={'active_only':True})
        self.assertEqual(response.status_code,200);ids={x['id'] for x in response.json()};self.assertNotIn(own['id'],ids);self.assertNotIn(foreign['id'],ids)
        self.assertEqual(self.client.get('/api/v1/employees',headers=self.headers(token),params={'active_only':False,'branch_id':b}).status_code,403)
        self.assertEqual(self.client.get('/api/v1/admin/dashboard/attendance',headers=self.headers(token)).json()['kpis']['total_employees'],0)
    def test_inactive_legacy_review_hidden_without_deleting_review(self):
        person=self.create();self.execute("INSERT INTO legacy_branch_review(employee_id,legacy_name,reason) VALUES(%s,NULL,'MISSING')",(person['id'],))
        path='/api/v1/branches/legacy-review'
        self.assertEqual(len(self.client.get(path,headers=self.headers()).json()),1)
        self.assertEqual(self.update(person,active=False).status_code,200)
        self.assertEqual(self.client.get(path,headers=self.headers()).json(),[])
        self.assertEqual(self.execute('SELECT count(*) FROM legacy_branch_review WHERE employee_id=%s',(person['id'],))[0][0],1)
    def test_upgrade_archived_unassigned_employee_and_history(self):
        schema='archivedupgrade_'+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as c:c.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f'-c search_path={schema}')
        encoded=self.execute('SELECT password_hash FROM employees WHERE id=%s',(self.admin_id,))[0][0]
        with psycopg.connect(url) as c:
            for path in sorted((Path(__file__).parents[1]/'migrations').glob('*.sql')):
                if int(path.name.split('_')[0])<=8:c.execute(path.read_text().strip().removeprefix('BEGIN;').removesuffix('COMMIT;'))
            c.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Fixture Manager','manager@legacy.test',%s,'ADMIN')",(encoded,))
            person=c.execute("INSERT INTO employees(name,email,password_hash,role,active) VALUES('Archived Fixture','archived@legacy.test',%s,'EMPLOYEE',false) RETURNING id",(encoded,)).fetchone()[0]
            row=c.execute("INSERT INTO attendance(employee_id,selfie_storage_key,in_lat,in_lon,capture_version) VALUES(%s,'historical.jpg',1,2,0) RETURNING id",(person,)).fetchone()[0]
            c.execute("INSERT INTO duty_reports(attendance_id,hospital_branch,employee_name,assigned_work,activity_counts,ip_files,ip_pages,op_files,op_pages,form_schema_version) VALUES(%s,'Legacy','Archived Fixture','History','{}',0,0,0,0,'legacy-v0')",(row,))
            original_columns,before=attendance_snapshot(c)
        with patch.dict(os.environ,{'DATABASE_URL':url}):
            migrate();migrate()
            self.assertEqual(self.client.post('/api/v1/auth/login',json={'identifier':'archived@legacy.test','password':self.password}).status_code,401)
            manager=self.login('manager@legacy.test',self.password)
            self.assertEqual(self.client.get('/api/v1/branches/legacy-review',headers=self.headers(manager)).json(),[])
            self.assertEqual(self.client.get('/api/v1/employees',headers=self.headers(manager),params={'active_only':True,'q':'Archived'}).json(),[])
        with psycopg.connect(url) as c:
            self.assertEqual(c.execute('SELECT active,branch_id FROM employees WHERE id=%s',(person,)).fetchone(),(False,None))
            self.assertEqual(attendance_snapshot(c,original_columns)[1],before)
            self.assertEqual(c.execute("SELECT administratively_closed FROM attendance").fetchall(),[(False,)])
            self.assertEqual(c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],23)
            self.assertEqual(c.execute('SELECT count(*) FROM branches').fetchone()[0],0)
