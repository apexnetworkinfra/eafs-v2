"""Proxy boundary tests and isolated, rollback-only PostgreSQL privilege checks."""
import os,json,unittest
from unittest.mock import patch,MagicMock
from fastapi import FastAPI,Request
from fastapi.testclient import TestClient
from app.trusted_proxy import TrustedProxyMiddleware

HOST='workforce.anstaacademy.online'
def application(required=False,trusted='172.30.250.2'):
    app=FastAPI();app.add_middleware(TrustedProxyMiddleware)
    @app.get('/echo')
    def echo(request:Request):return {'ip':request.client.host,'scheme':request.url.scheme}
    @app.get('/health/live')
    def health():return {'status':'ok'}
    return app
class ProxyTests(unittest.TestCase):
    def request(self,peer,headers=None,required=False,path='/echo'):
        env={'TRUSTED_PROXY_IPS':'172.30.250.2','REQUIRE_TRUSTED_PROXY':'1' if required else '0','PUBLIC_API_HOST':HOST}
        with patch.dict(os.environ,env):
            with TestClient(application(),client=(peer,45000)) as client:return client.get(path,headers=headers or {})
    def forwarded(self,ip='198.51.100.10',scheme='https'):return {'Host':HOST,'X-Forwarded-For':ip,'X-Forwarded-Proto':scheme}
    def test_untrusted_forwarded_headers_ignored(self):
        r=self.request('198.51.100.90',self.forwarded());self.assertEqual(r.json(),{'ip':'198.51.100.90','scheme':'http'})
    def test_trusted_ip_and_https_scheme(self):self.assertEqual(self.request('172.30.250.2',self.forwarded(),True).json(),{'ip':'198.51.100.10','scheme':'https'})
    def test_ipv6_canonicalized(self):self.assertEqual(self.request('172.30.250.2',self.forwarded('2001:0db8:0:0::1'),True).json()['ip'],'2001:db8::1')
    def test_ipv4_mapped_normalized(self):self.assertEqual(self.request('172.30.250.2',self.forwarded('::ffff:198.51.100.10'),True).json()['ip'],'198.51.100.10')
    def test_chain_rejected(self):self.assertEqual(self.request('172.30.250.2',self.forwarded('198.51.100.10, 203.0.113.1'),True).status_code,400)
    def test_duplicate_header_rejected(self):
        h=[('Host',HOST),('X-Forwarded-Proto','https'),('X-Forwarded-For','198.51.100.10'),('X-Forwarded-For','203.0.113.1')];self.assertEqual(self.request('172.30.250.2',h,True).status_code,400)
    def test_invalid_ip_rejected(self):self.assertEqual(self.request('172.30.250.2',self.forwarded('bad'),True).status_code,400)
    def test_missing_and_insecure_proto_rejected(self):
        self.assertEqual(self.request('172.30.250.2',{'Host':HOST,'X-Forwarded-For':'198.51.100.10'},True).status_code,400);self.assertEqual(self.request('172.30.250.2',self.forwarded(scheme='http'),True).status_code,400)
    def test_direct_production_requests_denied(self):self.assertEqual(self.request('172.29.0.10',self.forwarded(),True).status_code,403)
    def test_local_health_only_exception(self):
        self.assertEqual(self.request('127.0.0.1',required=True,path='/health/live').status_code,200);self.assertEqual(self.request('127.0.0.1',required=True).status_code,403)
    def test_public_host_checked(self):
        h=self.forwarded();h['Host']='other.invalid';self.assertEqual(self.request('172.30.250.2',h,True).status_code,400)
    def test_wildcard_and_network_trust_fail_closed(self):
        for value in ('*','172.30.250.0/24'):
            with self.subTest(value=value),patch.dict(os.environ,{'TRUSTED_PROXY_IPS':value,'REQUIRE_TRUSTED_PROXY':'0'}),self.assertRaises(RuntimeError):TrustedProxyMiddleware(None)
    def test_production_missing_configuration_fails(self):
        with patch.dict(os.environ,{'TRUSTED_PROXY_IPS':'','REQUIRE_TRUSTED_PROXY':'1','PUBLIC_API_HOST':HOST}),self.assertRaises(RuntimeError):TrustedProxyMiddleware(None)
    def test_reminder_lock_prevents_overlap(self):
        from ops.reminders import once
        conn=MagicMock();conn.execute.return_value.fetchone.return_value={'acquired':False}
        with patch('ops.reminders.database') as db,patch('ops.reminders.reminders') as produce:
            db.return_value.__enter__.return_value=conn;self.assertFalse(once());produce.assert_not_called()

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Isolated PostgreSQL required')
class ProxyLoginTests(unittest.TestCase):
    def setUp(self):
        import test_identity as f
        for name in ('execute','login','headers','branch','create','update'):setattr(type(self),name,getattr(f.IdentityTests,name))
        f.IdentityTests.setUp(self)
    def proxy_client(self,peer,trusted):
        app=application();from app.identity import router;app.include_router(router)
        return TestClient(app,client=(peer,45000))
    def test_real_client_throttling_does_not_lock_other_clients(self):
        with patch.dict(os.environ,{'TRUSTED_PROXY_IPS':'172.30.250.2','REQUIRE_TRUSTED_PROXY':'1','PUBLIC_API_HOST':HOST}):
            c=self.proxy_client('172.30.250.2',True);headers={'Host':HOST,'X-Forwarded-Proto':'https','X-Forwarded-For':'198.51.100.10'}
            for i in range(10):self.assertEqual(c.post('/api/v1/auth/login',headers=headers,json={'email':f'bad{i}@example.test','password':'incorrect'}).status_code,401)
            self.assertEqual(c.post('/api/v1/auth/login',headers=headers,json={'email':'another@example.test','password':'incorrect'}).status_code,429)
            headers['X-Forwarded-For']='198.51.100.11';r=c.post('/api/v1/auth/login',headers=headers,json={'email':'admin@example.test','password':self.password});self.assertEqual(r.status_code,200)
    def test_untrusted_spoof_cannot_rotate_throttle_bucket(self):
        with patch.dict(os.environ,{'TRUSTED_PROXY_IPS':'172.30.250.2','REQUIRE_TRUSTED_PROXY':'0','PUBLIC_API_HOST':HOST}):
            c=self.proxy_client('198.51.100.50',False)
            for i in range(10):self.assertEqual(c.post('/api/v1/auth/login',headers={'X-Forwarded-For':f'203.0.113.{i+1}'},json={'email':f'bad{i}@example.test','password':'incorrect'}).status_code,401)
            self.assertEqual(c.post('/api/v1/auth/login',headers={'X-Forwarded-For':'203.0.113.99'},json={'email':'last@example.test','password':'incorrect'}).status_code,429)

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Isolated PostgreSQL required')
class RuntimePrivilegeTests(unittest.TestCase):
    def test_migrations_and_restricted_runtime_rollback_only(self):
        import psycopg
        from psycopg import sql
        from psycopg.rows import dict_row
        from uuid import uuid4
        from app.migrate import apply_migrations
        from ops.migrate import grant_runtime
        tag=uuid4().hex[:18];schema='deploytest_'+tag;owner='deployowner_'+tag;runtime='deployruntime_'+tag
        conn=psycopg.connect(os.environ['EAFS_TEST_DATABASE_URL'],row_factory=dict_row)
        try:
            conn.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(owner)));conn.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(runtime)))
            conn.execute(sql.SQL('CREATE SCHEMA {} AUTHORIZATION {}').format(sql.Identifier(schema),sql.Identifier(owner)))
            conn.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(owner)));conn.execute(sql.SQL('SET LOCAL search_path TO {},pg_catalog').format(sql.Identifier(schema)))
            apply_migrations(conn);grant_runtime(conn,schema,runtime)
            conn.execute('RESET ROLE');conn.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(runtime)))
            self.assertEqual([r['version'] for r in conn.execute('SELECT version FROM schema_migrations ORDER BY version')],list(range(1,24)))
            manager=conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES('Test Manager','manager@example.test','isolated-test-hash','MANAGER') RETURNING id").fetchone()['id']
            conn.execute("INSERT INTO login_attempts(key_hash) VALUES('isolated-client')")
            person=conn.execute("INSERT INTO employees(name,email,password_hash,role,active) VALUES('Archived Test','employee@example.test','isolated-test-hash','EMPLOYEE',false) RETURNING id").fetchone()['id']
            branch=conn.execute("INSERT INTO branches(name,created_by) VALUES('Isolated branch',%s) RETURNING id",(manager,)).fetchone()['id']
            conn.execute('UPDATE employees SET active=true,branch_id=%s WHERE id=%s',(branch,person))
            conn.execute("SELECT notify_user(%s,'CORRECTION_APPROVED',NULL,'Corrections','privilege-test','EMPLOYEE',%s,clock_timestamp())",(person,branch))
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM notifications').fetchone()['n'],1)
            for statement in ('CREATE TABLE forbidden(id integer)','UPDATE schema_migrations SET version=99','DELETE FROM employees','ALTER TABLE employees ADD COLUMN forbidden integer'):
                with self.subTest(statement=statement),self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with conn.transaction():conn.execute(statement)
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM employees').fetchone()['n'],2)
        finally:conn.rollback();conn.close() # roles/schema/data NEVER persist
