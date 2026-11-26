import os,io,json,base64,secrets,unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas
import test_identity as f

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class Module3Tests(unittest.TestCase):
    execute=f.IdentityTests.execute;login=f.IdentityTests.login;headers=f.IdentityTests.headers;branch=f.IdentityTests.branch;create=f.IdentityTests.create;update=f.IdentityTests.update
    def setUp(self):
        f.IdentityTests.setUp(self)
        self.keys=patch.dict(os.environ,{'JOINING_DATA_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),'EMPLOYEE_ID_PREFIX':'TEST_'});self.keys.start();self.addCleanup(self.keys.stop)
        self.a=self.branch('North');self.b=self.branch('South')
    def draft(self,token=None,**changes):
        r=self.client.post('/api/v1/joining',headers=self.headers(token),json=changes);self.assertEqual(r.status_code,201,r.text);return r.json()
    def photo(self,id,token=None):
        out=io.BytesIO();Image.new('RGB',(240,300),'teal').save(out,'JPEG');r=self.client.post('/api/v1/joining/'+id+'/documents?kind=PHOTO',headers={**self.headers(token),'Content-Type':'image/jpeg'},content=out.getvalue());self.assertEqual(r.status_code,201,r.text);return r.json()
    def full(self,**changes):return self.draft(name='Test Employee',pan='ABCDE1234F',aadhaar='234567890123',mobile='9876543210',email='joined@example.test',branch_id=self.a,designation='Engineer',daily_rate='500.00',**changes)
    def finish(self,id,token=None):return self.client.post('/api/v1/joining/'+id+'/complete',headers=self.headers(token),json={'temporary_password':self.password})
    def get(self,path='',token=None,**params):return self.client.get('/api/v1/joining'+path,headers=self.headers(token),params=params)
    def test_draft_incomplete_edit_no_login_or_id(self):
        d=self.draft();self.assertEqual(d['status'],'DRAFT');self.assertIsNone(d['employee_code']);self.assertIsNone(d['employee_id'])
        self.assertEqual(self.execute('SELECT count(*) FROM employees')[0][0],1)
        r=self.client.put('/api/v1/joining/'+d['id'],headers=self.headers(),json={'name':'Saved draft'});self.assertEqual(r.status_code,200)
        self.assertEqual(self.finish(d['id']).status_code,422);self.assertEqual(self.get(status='DRAFT').json()['records'][0]['name'],'Saved draft')
        self.assertEqual(self.get('/'+d['id']+'/id-card.pdf').status_code,409)
    def test_explicit_completion_and_concurrent_id_once(self):
        d=self.full();self.photo(d['id']);self.assertIsNone(self.get('/'+d['id']).json()['employee_id'])
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:self.finish(d['id']),range(2)))
        self.assertEqual([r.status_code for r in results],[200,200]);self.assertEqual(results[0].json()['employee_code'],results[1].json()['employee_code'])
        self.assertEqual(self.execute("SELECT count(*) FROM employees WHERE role='EMPLOYEE'")[0][0],1)
        second=self.draft(name='Second',pan='ABCDE1234F',aadhaar='234567890123',mobile='9876543210',email='second@example.test',branch_id=self.b)
        self.photo(second['id']);r=self.finish(second['id']);self.assertEqual(r.status_code,200);self.assertNotEqual(r.json()['employee_code'],results[0].json()['employee_code'])
    def test_missing_photo_fields_and_config_block_complete(self):
        d=self.full();self.assertEqual(self.finish(d['id']).status_code,422);self.photo(d['id'])
        with patch.dict(os.environ,{'EMPLOYEE_ID_PREFIX':''}):self.assertEqual(self.finish(d['id']).status_code,503)
        with patch.dict(os.environ,{'JOINING_DATA_KEY':''}):self.assertEqual(self.get('/'+d['id']).status_code,503)
    def test_branch_scope_and_employee_rejection(self):
        hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);token=self.login(hr['email'],self.password)
        d=self.draft(token,name='HR draft');self.assertEqual(d['branch_id'],self.a)
        self.assertEqual(self.client.post('/api/v1/joining',headers=self.headers(token),json={'branch_id':self.b}).status_code,403)
        other=self.draft(name='Other branch',branch_id=self.b)
        self.assertEqual(self.get('/'+other['id'],token).status_code,404)
        self.assertEqual(self.client.put('/api/v1/joining/'+other['id'],headers=self.headers(token),json={'name':'Denied'}).status_code,404)
        self.assertEqual(self.finish(other['id'],token).status_code,404)
        self.assertEqual(self.get(token=token,branch_id=self.b).status_code,403)
        self.assertEqual(len(self.get().json()['records']),2)
        e=self.create(branch_id=self.a);et=self.login(e['email'],self.password)
        self.assertEqual(self.get(token=et).status_code,403);self.assertEqual(self.client.post('/api/v1/joining',headers=self.headers(et),json={}).status_code,403)
        self.assertEqual(self.finish(d['id'],et).status_code,403)
    def test_password_change_gate_and_own_profile_read_only(self):
        d=self.full();self.photo(d['id']);done=self.finish(d['id']).json();code=done['employee_code'];token=self.login(code,self.password)
        self.assertTrue(self.client.get('/api/v1/auth/me',headers=self.headers(token)).json()['must_change_password'])
        self.assertEqual(self.client.get('/api/v1/profile',headers=self.headers(token)).status_code,403)
        self.assertEqual(self.client.get('/api/v1/attendance/today',headers=self.headers(token)).status_code,403)
        next=secrets.token_urlsafe(24)
        body={'current_password':'incorrect','new_password':next,'confirmation':next}
        self.assertEqual(self.client.post('/api/v1/auth/change-password',headers=self.headers(token),json=body).status_code,403)
        body['current_password']=self.password;body['confirmation']='not-matching-password';self.assertEqual(self.client.post('/api/v1/auth/change-password',headers=self.headers(token),json=body).status_code,422)
        body['confirmation']=next;self.assertEqual(self.client.post('/api/v1/auth/change-password',headers=self.headers(token),json=body).status_code,204)
        self.assertEqual(self.client.get('/api/v1/auth/me',headers=self.headers(token)).status_code,401)
        token=self.login(code,next);r=self.client.get('/api/v1/profile',headers=self.headers(token));self.assertEqual(r.status_code,200);self.assertEqual(r.json()['designation'],'Engineer');self.assertNotIn('pan',r.json());self.assertNotIn('aadhaar',r.json())
        self.assertEqual(self.client.put('/api/v1/profile',headers=self.headers(token),json={'name':'Denied'}).status_code,405)
        self.assertEqual(self.client.get('/api/v1/profile/photo',headers=self.headers(token)).status_code,200)
        self.assertEqual(self.get('/'+d['id'],token).status_code,403)
    def test_completed_edits_id_immutable_and_no_transfer(self):
        d=self.full();self.photo(d['id']);done=self.finish(d['id']).json();code=done['employee_code']
        data={k:v for k,v in d.items() if k in ('name','pan','aadhaar','mobile','email','branch_id','designation')};data['name']='Updated employee';data['designation']='Senior Engineer'
        r=self.client.put('/api/v1/joining/'+d['id'],headers=self.headers(),json=data);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['employee_code'],code)
        data['employee_code']='REPLACE';self.assertEqual(self.client.put('/api/v1/joining/'+d['id'],headers=self.headers(),json=data).status_code,422);data.pop('employee_code')
        data['branch_id']=self.b;self.assertEqual(self.client.put('/api/v1/joining/'+d['id'],headers=self.headers(),json=data).status_code,409)
        self.assertEqual(self.finish(d['id']).json()['employee_code'],code)
        import psycopg
        with self.assertRaises(psycopg.errors.RaiseException):self.execute("UPDATE employees SET employee_code='CHANGED' WHERE id=%s",(done['employee_id'],))
    def test_documents_encrypted_authorized_pdf_and_history(self):
        d=self.full();photo=self.photo(d['id']);self.photo(d['id']);done=self.finish(d['id']);self.assertEqual(done.status_code,200)
        row=self.execute('SELECT encrypted_profile FROM joining_records WHERE id=%s',(d['id'],))[0][0];self.assertNotIn(b'234567890123',bytes(row));self.assertNotIn(b'ABCDE1234F',bytes(row))
        listing=self.get(status='COMPLETE').json()['records'][0];self.assertNotIn('aadhaar',listing);self.assertNotIn('daily_rate',listing)
        output=io.BytesIO();pdf=Canvas(output);pdf.drawString(20,20,'Education certificate');pdf.save()
        r=self.client.post('/api/v1/joining/'+d['id']+'/documents?kind=EDUCATION',headers={**self.headers(),'Content-Type':'application/pdf'},content=output.getvalue());self.assertEqual(r.status_code,201,r.text)
        bad=self.client.post('/api/v1/joining/'+d['id']+'/documents?kind=RESUME',headers={**self.headers(),'Content-Type':'application/pdf'},content=b'%PDF-FAKE\n/JavaScript\n%%EOF');self.assertEqual(bad.status_code,415)
        self.assertEqual(self.client.post('/api/v1/joining/'+d['id']+'/documents?kind=OTHER',headers={**self.headers(),'Content-Type':'text/html'},content=b'<script/>').status_code,415)
        self.assertEqual(self.client.get('/api/v1/joining/'+d['id']+'/documents/'+photo['id']).status_code,401)
        hr=self.create('southhr@example.test','LOCATION_ADMIN',branch_id=self.b);token=self.login(hr['email'],self.password)
        self.assertEqual(self.get('/'+d['id']+'/documents/'+photo['id'],token).status_code,404);self.assertEqual(self.get('/'+d['id']+'/id-card.pdf',token).status_code,404)
        card=self.get('/'+d['id']+'/id-card.pdf');self.assertEqual(card.status_code,200);reader=PdfReader(io.BytesIO(card.content));self.assertEqual(len(reader.pages),1);text=reader.pages[0].extract_text();self.assertIn('Test Employee',text);self.assertIn(done.json()['employee_code'],text);self.assertNotIn('234567890123',text)
        self.assertEqual(self.execute("SELECT count(*) FROM joining_documents WHERE joining_id=%s AND kind='PHOTO'",(d['id'],))[0][0],2)
    def test_hr_completes_own_branch_and_generates_card(self):
        hr=self.create('hr@example.test','LOCATION_ADMIN',branch_id=self.a);token=self.login(hr['email'],self.password)
        d=self.draft(token,name='HR employee',pan='ABCDE1234F',aadhaar='234567890123',mobile='9876543210',email='hrjoined@example.test');self.photo(d['id'],token)
        self.assertEqual(self.finish(d['id'],token).status_code,200);self.assertEqual(self.get('/'+d['id']+'/id-card.pdf',token).status_code,200)
    def test_invalid_identity_and_no_secret_echo(self):
        for values in ({'pan':'bad'},{'aadhaar':'123'},{'mobile':'1'},{'daily_rate':'-1'},{'email':'wrong'}):
            r=self.client.post('/api/v1/joining',headers=self.headers(),json=values);self.assertEqual(r.status_code,422);self.assertNotIn('input',r.text)
        d=self.full();self.photo(d['id']);self.assertEqual(self.finish(d['id']).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={'email':d['email'],'password':self.password}).status_code,401)

    def test_inactive_branch_blocks_completion_but_retains_completed_editing(self):
        d=self.full();self.photo(d['id']);self.execute('UPDATE branches SET active=false WHERE id=%s',(self.a,))
        self.assertEqual(self.finish(d['id']).status_code,422)
        self.execute('UPDATE branches SET active=true WHERE id=%s',(self.a,));done=self.finish(d['id']).json()
        self.execute('UPDATE employees SET active=false WHERE id=%s',(done['employee_id'],));self.execute('UPDATE branches SET active=false WHERE id=%s',(self.a,))
        data={k:v for k,v in d.items() if k in ('name','pan','aadhaar','mobile','email','branch_id')};data['designation']='Historical correction'
        response=self.client.put('/api/v1/joining/'+d['id'],headers=self.headers(),json=data)
        self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['employee_code'],done['employee_code'])
        self.assertEqual(self.get(status='COMPLETE').json()['records'],[])
        self.assertEqual(len(self.get(status='COMPLETE',include_inactive=True).json()['records']),1)
