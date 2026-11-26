"""Module 2 uses only isolated PostgreSQL fixture schemas."""
import os,unittest
import test_identity as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module2Tests(unittest.TestCase):
    setUp=fixtures.IdentityTests.setUp
    execute=fixtures.IdentityTests.execute;login=fixtures.IdentityTests.login;headers=fixtures.IdentityTests.headers
    branch=fixtures.IdentityTests.branch;create=fixtures.IdentityTests.create;update=fixtures.IdentityTests.update
    def get(self,path,token=None,**params):return self.client.get('/api/v1/branches'+path,headers=self.headers(token),params=params)
    def status(self,id,active,token=None):return self.client.post('/api/v1/branches/'+id+('/activate' if active else '/deactivate'),headers=self.headers(token))
    def test_create_edit_duplicate_validation_and_identity(self):
        r=self.client.post('/api/v1/branches',headers=self.headers(),json={'name':'  North  ','address':'  Street  '});self.assertEqual(r.status_code,201)
        b=r.json();self.assertEqual((b['name'],b['address']),('North','Street'))
        self.assertEqual(self.client.post('/api/v1/branches',headers=self.headers(),json={'name':' NORTH '}).status_code,409)
        self.assertEqual(self.client.post('/api/v1/branches',headers=self.headers(),json={'name':'   '}).status_code,422)
        e=self.create(branch_id=b['id']);r=self.client.put('/api/v1/branches/'+b['id'],headers=self.headers(),json={'name':'Renamed','address':'New address'})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()['id'],b['id'])
        self.assertEqual(str(self.execute('SELECT branch_id FROM employees WHERE id=%s',(e['id'],))[0][0]),b['id'])
    def test_status_and_assignment_safety(self):
        b=self.branch();self.assertEqual(self.status(b,False).status_code,200)
        self.assertEqual(self.get('',active_only=True).json(),[])
        self.assertEqual(self.get('/selection').json(),[])
        self.assertEqual(self.client.post('/api/v1/employees',headers=self.headers(),json={'name':'New','email':'new@example.test','password':self.password,'role':'EMPLOYEE','branch_id':b}).status_code,422)
        self.assertEqual(self.status(b,True).status_code,200)
        self.create(branch_id=b);self.assertEqual(self.status(b,False).status_code,409)
        self.assertTrue(self.get('/'+b).json()['active'])
    def test_hr_blocks_deactivation_and_counts_exclude_archived(self):
        b=self.branch();hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=b)
        e=self.create(branch_id=b);self.update(e,active=False)
        row=self.get('/'+b).json();self.assertEqual(row['employee_count'],0);self.assertEqual(row['location_admin'],hr['name'])
        self.assertEqual(self.status(b,False).status_code,409)
        self.update(hr,active=False);self.assertEqual(self.status(b,False).status_code,200)
        row=self.get('/'+b).json();self.assertIsNone(row['location_admin']);self.assertEqual(row['employee_count'],0)
        self.assertEqual(self.execute('SELECT count(*) FROM employees WHERE branch_id=%s',(b,))[0][0],2)
    def test_permissions_selection_and_filtering(self):
        a=self.branch('North');b=self.branch('South');hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=a);e=self.create(branch_id=a)
        for person in (hr,e):
            token=self.login(person['email'],self.password)
            self.assertEqual(self.get('/'+b,token).status_code,403)
            self.assertEqual(self.status(b,False,token).status_code,403)
            self.assertEqual(self.status(b,True,token).status_code,403)
            self.assertEqual(self.client.post('/api/v1/branches',headers=self.headers(token),json={'name':'Denied'}).status_code,403)
            self.assertEqual(self.client.put('/api/v1/branches/'+b,headers=self.headers(token),json={'name':'Denied'}).status_code,403)
        token=self.login(hr['email'],self.password)
        self.assertEqual([x['id'] for x in self.get('/selection',token).json()],[a])
        self.assertEqual(self.get('/selection',self.login(e['email'],self.password)).status_code,403)
        self.assertEqual({x['id'] for x in self.get('/selection').json()},{a,b})
        self.assertEqual([x['id'] for x in self.get('',q=' nort ').json()],[a])
        self.assertEqual(self.get('',q='%').json(),[])
        self.assertEqual(self.get('/00000000-0000-0000-0000-000000000000').status_code,404)
    def test_report_history_survives_rename_and_deactivation(self):
        b=self.branch();e=self.create(branch_id=b);token=self.login(e['email'],self.password)
        r=self.client.post('/api/v1/direct-service-reports',headers={**self.headers(token),'Idempotency-Key':__import__('uuid').uuid4().hex},json={'customer_site':'Test','service_address':'Test','work_description':'Test performed'})
        self.assertEqual(r.status_code,201,r.text);before=self.execute('SELECT id,branch_id,employee_id FROM direct_service_reports')
        self.client.put('/api/v1/branches/'+b,headers=self.headers(),json={'name':'Renamed'})
        self.update(e,active=False);self.assertEqual(self.status(b,False).status_code,200)
        self.assertEqual(self.execute('SELECT id,branch_id,employee_id FROM direct_service_reports'),before)
        self.assertEqual(len(self.client.get('/api/v1/direct-service-reports',headers=self.headers()).json()['records']),1)

