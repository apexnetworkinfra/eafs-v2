"""Real PostgreSQL tests. Set EAFS_TEST_DATABASE_URL to a dedicated local test cluster.
Each test creates a fresh random schema. Existing schemas/records are never truncated.
"""
import os
import secrets
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import psycopg
from psycopg.conninfo import make_conninfo
from fastapi.testclient import TestClient
from app.main import app
from app.bootstrap import bootstrap
from app.migrate import migrate
from app.security import digest, verify

@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"), "Real test PostgreSQL URL required")
class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.base=os.environ["EAFS_TEST_DATABASE_URL"]
        self.schema="identity_"+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:
            conn.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(self.schema)))
        self.url=make_conninfo(self.base,options=f"-c search_path={self.schema}")
        self.env=patch.dict(os.environ,{"DATABASE_URL":self.url});self.env.start();self.addCleanup(self.env.stop)
        migrate()
        self.password=secrets.token_urlsafe(20)
        self.admin_id=bootstrap("admin@example.test","Administrator",self.password)
        self.client=TestClient(app)
        self.admin=self.login("admin@example.test",self.password)

    def execute(self,sql,args=()):
        conn=psycopg.connect(self.url)
        try:
            with conn:
                cur=conn.execute(sql,args)
                return cur.fetchall() if cur.description else []
        finally:
            conn.close()

    def login(self,email,password):
        response=self.client.post("/api/v1/auth/login",json={"email":email,"password":password})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()["access_token"]

    def headers(self,token=None):return {"Authorization":"Bearer "+(token or self.admin)}

    def branch(self,name='Fixture Branch'):
        rows=self.client.get('/api/v1/branches',headers=self.headers()).json()
        found=next((r for r in rows if r['name']==name),None)
        if found:return found['id']
        result=self.client.post('/api/v1/branches',headers=self.headers(),json={'name':name})
        self.assertEqual(result.status_code,201,result.text);return result.json()['id']

    def create(self,email="employee@example.test",role="EMPLOYEE",password=None,branch_id=None):
        if role=='ADMIN':role='LOCATION_ADMIN' # Historical fixture naming only.
        branch_id=branch_id or self.branch()
        if role=='LOCATION_ADMIN' and self.execute("SELECT 1 FROM employees WHERE role='LOCATION_ADMIN' AND branch_id=%s",(branch_id,)):
            branch_id=self.branch('Fixture HR '+str(uuid4()))
        response=self.client.post("/api/v1/employees",headers=self.headers(),json={"name":"Employee","email":email,"role":role,"password":password or self.password,'branch_id':branch_id})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def update(self,employee,**changes):
        body={key:employee[key] for key in ("name","email","role","active","branch_id")};body.update(changes)
        if body['role']=='ADMIN':body['role']='LOCATION_ADMIN'
        return self.client.put("/api/v1/employees/"+employee["id"],headers=self.headers(),json=body)

    def test_login_and_hash_storage(self):
        employee=self.create();token=self.login(employee["email"],self.password)
        profile=self.client.get("/api/v1/auth/me",headers=self.headers(token))
        self.assertEqual(profile.status_code,200);self.assertEqual(profile.json()["role"],"EMPLOYEE")
        self.assertNotIn("password_hash",profile.json())
        encoded=self.execute("SELECT password_hash FROM employees WHERE id=%s",(employee["id"],))[0][0]
        self.assertTrue(encoded.startswith("$argon2id$"));self.assertTrue(verify(encoded,self.password))
        stored=self.execute("SELECT token_hash FROM auth_sessions WHERE token_hash=%s",(digest(token),))[0][0]
        self.assertNotEqual(stored,token)

    def test_invalid_credentials_and_inactive_login(self):
        for email in ("admin@example.test","unknown@example.test"):
            self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":email,"password":"incorrect"}).status_code,401)
        employee=self.create();self.assertEqual(self.update(employee,active=False).status_code,200)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":employee["email"],"password":self.password}).status_code,401)

    def test_session_expiration(self):
        self.execute("UPDATE auth_sessions SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE token_hash=%s",(digest(self.admin),))
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers()).status_code,401)

    def test_logout_and_revocation(self):
        self.assertEqual(self.client.post("/api/v1/auth/logout",headers=self.headers()).status_code,204)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers()).status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/logout",headers=self.headers()).status_code,401)

    def test_missing_and_forged_tokens(self):
        self.assertEqual(self.client.get("/api/v1/employees").status_code,401)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers("forged")).status_code,401)

    def test_admin_create_edit_search_and_details(self):
        employee=self.create()
        updated=self.update(employee,name="Field Specialist",email="field@example.test")
        self.assertEqual(updated.status_code,200)
        response=self.client.get("/api/v1/employees?q=Specialist",headers=self.headers())
        self.assertEqual([r["id"] for r in response.json()],[employee["id"]])
        self.assertEqual(self.client.get("/api/v1/employees/"+employee["id"],headers=self.headers()).json()["email"],"field@example.test")
        self.assertEqual(self.client.get("/api/v1/employees?q=%25",headers=self.headers()).json(),[])
        self.assertEqual(self.client.get("/api/v1/employees?q=unknown",headers=self.headers()).json(),[])

    def test_deactivation_revokes_and_preserves_employee(self):
        employee=self.create();token=self.login(employee["email"],self.password)
        self.assertEqual(self.update(employee,active=False).status_code,200)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers(token)).status_code,401)
        self.assertEqual(self.execute("SELECT active FROM employees WHERE id=%s",(employee["id"],)),[(False,)])
        self.assertEqual(self.update(employee,active=True).status_code,200)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers(token)).status_code,401)
        self.login(employee["email"],self.password)

    def test_employee_cannot_manage_or_view_others(self):
        employee=self.create();token=self.login(employee["email"],self.password);headers=self.headers(token)
        self.assertEqual(self.client.get("/api/v1/employees",headers=headers).status_code,403)
        self.assertEqual(self.client.get("/api/v1/employees/"+self.admin_id,headers=headers).status_code,403)
        self.assertEqual(self.client.get("/api/v1/employees/"+employee["id"],headers=headers).status_code,200)
        self.assertEqual(self.client.post("/api/v1/employees",headers=headers,json={"name":"X","email":"x@example.test","role":"ADMIN","password":self.password}).status_code,403)
        self.assertEqual(self.client.put("/api/v1/employees/"+self.admin_id,headers=headers,json={"name":"X","email":"x@example.test","role":"EMPLOYEE","active":False}).status_code,403)

    def test_duplicate_email_validation_and_three_roles(self):
        self.create()
        base={"name":"Other","email":"EMPLOYEE@example.test","role":"EMPLOYEE","password":self.password,"branch_id":self.branch()}
        self.assertEqual(self.client.post("/api/v1/employees",headers=self.headers(),json=base).status_code,409)
        for changes in ({"role":"LEAD"},{"email":"invalid"},{"password":"short"},{"name":" "}):
            body=dict(base);body.update(changes)
            self.assertEqual(self.client.post("/api/v1/employees",headers=self.headers(),json=body).status_code,422)

    def test_password_change_revokes_existing_sessions(self):
        employee=self.create();token=self.login(employee["email"],self.password);new_password=secrets.token_urlsafe(20)
        self.assertEqual(self.update(employee,password=new_password).status_code,200)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers=self.headers(token)).status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":employee["email"],"password":self.password}).status_code,401)
        self.login(employee["email"],new_password)

    def test_role_change_revokes_and_grants_new_role(self):
        employee=self.create();token=self.login(employee["email"],self.password)
        self.assertEqual(self.update(employee,role="ADMIN").status_code,200)
        self.assertEqual(self.client.get("/api/v1/employees",headers=self.headers(token)).status_code,401)
        new_token=self.login(employee["email"],self.password)
        self.assertEqual(self.client.get("/api/v1/employees",headers=self.headers(new_token)).status_code,200)

    def test_last_admin_protected_and_bootstrap_not_public(self):
        me=self.client.get("/api/v1/auth/me",headers=self.headers()).json()
        self.assertEqual(self.update(me,active=False).status_code,409)
        self.assertEqual(self.update(me,role="EMPLOYEE").status_code,409)
        with self.assertRaises(RuntimeError):bootstrap("second@example.test","Second",self.password)

    def test_rate_limit_persists_failures(self):
        for _ in range(10):
            self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":"unknown@example.test","password":"bad"}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":"unknown@example.test","password":"bad"}).status_code,429)
        self.assertEqual(self.execute("SELECT max(failures) FROM login_attempts")[0][0],10)

    def test_concurrent_admin_demotions_keep_one_admin(self):
        from concurrent.futures import ThreadPoolExecutor
        other=self.create(email="second@example.test",role="ADMIN")
        other_token=self.login(other["email"],self.password)
        me=self.client.get("/api/v1/auth/me",headers=self.headers()).json()
        def demote(pair):
            person,token=pair
            body={key:person[key] for key in ("name","email","role","active")};body["role"]="EMPLOYEE"
            with TestClient(app) as client:
                return client.put("/api/v1/employees/"+person["id"],headers=self.headers(token),json=body).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses=list(executor.map(demote,[(me,self.admin),(other,other_token)]))
        self.assertEqual(sorted(statuses),[403,409])
        self.assertEqual(self.execute("SELECT count(*) FROM employees WHERE active AND role='MANAGER'")[0][0],1)

    def test_audit_events_are_persisted_and_immutable(self):
        employee=self.create();self.update(employee,name="Updated")
        actions=self.execute("SELECT action FROM audit_events WHERE entity_id=%s ORDER BY id",(employee["id"],))
        self.assertEqual(actions,[("EMPLOYEE_CREATED",),("EMPLOYEE_UPDATED",)])
        with self.assertRaises(psycopg.Error):self.execute("UPDATE audit_events SET action='changed' WHERE entity_id=%s",(employee["id"],))

    def test_migration_idempotency_and_database_health(self):
        migrate()
        self.assertEqual(self.execute("SELECT version FROM schema_migrations ORDER BY version"),[(1,),(2,),(3,),(4,),(5,),(6,),(7,),(8,),(9,),(10,),(11,),(12,),(13,),(14,),(15,),(16,),(17,)])
        self.assertEqual(self.execute("SELECT count(*) FROM employees")[0][0],1)
        self.assertEqual(self.client.get("/health/ready").status_code,200)

    def test_upgrade_existing_v1_preserves_employee(self):
        schema="upgrade_"+uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as conn:conn.execute(psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema)))
        url=make_conninfo(self.base,options=f"-c search_path={schema}")
        with psycopg.connect(url) as conn:
            conn.execute((Path(__file__).resolve().parents[1]/"migrations/001_initial.sql").read_text().strip().removeprefix("BEGIN;").removesuffix("COMMIT;"))
            conn.execute("INSERT INTO employees(name,email,password_hash,role) VALUES ('Existing','existing@example.test','preserved','EMPLOYEE')")
        with patch.dict(os.environ,{"DATABASE_URL":url}):migrate();migrate()
        with psycopg.connect(url) as conn:
            self.assertEqual(conn.execute("SELECT name,password_hash FROM employees").fetchall(),[("Existing","preserved")])
            self.assertEqual(conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall(),[(1,),(2,),(3,),(4,),(5,),(6,),(7,),(8,),(9,),(10,),(11,),(12,),(13,),(14,),(15,),(16,),(17,)])

    def test_password_whitespace_is_preserved(self):
        password=" "+self.password+" "
        employee=self.create(password=password)
        self.login(employee["email"],password)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":employee["email"],"password":password.strip()}).status_code,401)

    def test_profile_persists_across_client_restart(self):
        employee=self.create();token=self.login(employee["email"],self.password)
        with TestClient(app) as restarted:
            self.assertEqual(restarted.get("/api/v1/auth/me",headers=self.headers(token)).json()["id"],employee["id"])

if __name__=="__main__":unittest.main()
