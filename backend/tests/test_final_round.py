"""Final round: expense claims (reimbursed through salary) and face match (review flag only)."""
import base64,io,os,secrets,unittest
from datetime import date,timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from PIL import Image
import test_attendance as f
import test_module8 as m8

def png(colour='red'):
    out=io.BytesIO();Image.new('RGB',(64,64),colour).save(out,'PNG');return out.getvalue()

def keyed(test):
    p=patch.dict(os.environ,{'JOINING_DATA_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()});p.start();test.addCleanup(p.stop)

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class ExpenseTests(unittest.TestCase):
    execute=f.AttendanceTests.execute;login=f.AttendanceTests.login;headers=f.AttendanceTests.headers
    create=f.AttendanceTests.create;update=f.AttendanceTests.update;branch=f.AttendanceTests.branch
    post=f.AttendanceTests.post;photo=f.AttendanceTests.photo;punch=f.AttendanceTests.punch
    def setUp(self):f.AttendanceTests.setUp(self);keyed(self)
    def today(self):return self.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
    def api(self,method,path,body=None,token=None,key=None,**params):
        return self.client.request(method,'/api/v1'+path,headers={**self.headers(token),'Idempotency-Key':str(key or uuid4())},json=body,params=params)
    def ok(self,r,code=200):
        self.assertEqual(r.status_code,code,r.text);return r.json()
    def claim(self,token=None,key=None,**values):
        body=dict(claim_date=str(self.today()),category='FUEL',amount='450.00',note='Site visit',bill_mime='image/png',bill_base64=base64.b64encode(png()).decode());body.update(values)
        return self.api('POST','/expenses',body,token or self.token,key)
    def hr(self,branch=None):
        p=self.create('hr'+uuid4().hex[:6]+'@test.example',role='LOCATION_ADMIN',branch_id=branch or self.person['branch_id']);return p,self.login(p['email'],self.password)

    def test_submit_bill_idempotency_and_rules(self):
        key=uuid4();a=self.claim(key=key);b=self.claim(key=key)
        self.assertEqual(a.status_code,201,a.text);self.assertEqual(a.json(),b.json());self.assertEqual(a.json()['status'],'PENDING')
        bill=self.client.get('/api/v1/expenses/'+a.json()['id']+'/bill',headers=self.headers(self.token))
        self.assertEqual(bill.headers['content-type'],'image/jpeg');self.assertTrue(bill.content.startswith(b'\xff\xd8'))
        self.assertEqual(self.claim(claim_date=str(self.today()+timedelta(days=1))).status_code,422)
        self.assertEqual(self.claim(bill_base64=base64.b64encode(b'not an image').decode()).status_code,415)
        self.assertEqual(self.claim(amount='0').status_code,422)
        self.assertEqual(self.execute('SELECT count(*) FROM expense_claims')[0][0],1)
        self.assertNotIn(b'\x89PNG',bytes(self.execute('SELECT bill_content FROM expense_claims')[0][0]))  # stored encrypted

    def test_approval_rules_notifications_and_cancel(self):
        row=self.ok(self.claim(),201)
        self.assertEqual(self.api('POST','/expenses/'+row['id']+'/approve',{},self.token).status_code,403)
        _,foreign=self.hr(self.branch('Elsewhere'))
        self.assertEqual(self.api('POST','/expenses/'+row['id']+'/approve',{},foreign).status_code,404)
        self.assertEqual(self.api('POST','/expenses/'+row['id']+'/reject',{'note':''}).status_code,422)
        hr,own=self.hr()
        self.assertEqual(self.ok(self.api('POST','/expenses/'+row['id']+'/approve',{'note':'OK'},own))['status'],'APPROVED')
        kinds=self.execute("SELECT kind FROM notifications WHERE reference_id=%s ORDER BY seq",(row['id'],))
        self.assertIn(('EXPENSE_SUBMITTED',),kinds);self.assertIn(('EXPENSE_APPROVED',),kinds)
        inbox=self.ok(self.client.get('/api/v1/notifications',headers=self.headers(self.token)))
        self.assertTrue(any('paid with your salary' in n['message'] for n in inbox['records']))
        second=self.ok(self.claim(category='FOOD'),201)
        self.assertEqual(self.ok(self.api('POST','/expenses/'+second['id']+'/cancel',{},self.token))['status'],'CANCELLED')
        mine=self.ok(self.claim(token=own),201);self.assertEqual(mine['status'],'PENDING')
        self.assertEqual(self.api('POST','/expenses/'+mine['id']+'/approve',{},own).status_code,403)
        self.assertEqual(self.ok(self.api('POST','/expenses/'+mine['id']+'/approve',{}))['status'],'APPROVED')
        boss=self.ok(self.claim(token=self.admin),201);self.assertEqual(boss['status'],'APPROVED')
        listed=self.ok(self.api('GET','/expenses',token=own,status='APPROVED'))
        self.assertTrue(all(r['branch_id']==self.person['branch_id'] for r in listed['records']))

    def test_monthly_limit_warns_but_does_not_block(self):
        self.ok(self.api('PUT','/settings/expenses',{'limits':{'FUEL':'500','FOOD':None}}))
        self.ok(self.claim(amount='300.00'),201)
        over=self.ok(self.claim(amount='300.00'),201)
        self.assertTrue(over['over_limit']);self.assertEqual(float(over['monthly_limit']),500.0);self.assertEqual(float(over['month_total']),600.0)
        self.assertFalse(self.ok(self.claim(category='FOOD',amount='9000.00'),201)['over_limit'])

    # ---------------- face match
    def consent(self,token=None):
        status=self.ok(self.api('GET','/face/me',token=token or self.token))
        return self.ok(self.api('POST','/face/me/consent',{'accept':True,'notice_version':status['notice_version']},token or self.token))

    def reference(self):
        return self.client.post('/api/v1/face/me/reference',content=png('blue'),headers={**self.headers(self.token),'Content-Type':'image/png'})

    def test_face_needs_consent_flags_mismatch_and_never_blocks(self):
        self.assertEqual(self.reference().status_code,409)
        self.assertEqual(self.api('POST','/face/me/consent',{'accept':True,'notice_version':'old'},self.token).status_code,409)
        self.consent();self.assertEqual(self.reference().status_code,200)
        from app import face
        from app.db import database
        vectors={'ref':[1.0,0.0,0.0],'same':[0.9,0.1,0.0],'other':[0.0,1.0,0.0]}
        import numpy as np
        calls=iter(['ref','other'])
        with patch.object(face,'signature',lambda data:np.array(vectors[next(calls)],dtype='float32')):
            with database() as conn:self.assertEqual(face.run_pass(conn),0)  # off by default: nothing processed
            self.ok(self.api('PUT','/settings/face',{'enabled':True,'strictness':'NORMAL'}))
            row=self.punch()  # the punch succeeds before any face check runs
            with database() as conn:self.assertEqual(face.run_pass(conn),1)
        check=self.execute('SELECT result,score FROM face_checks WHERE attendance_id=%s',(row['id'],))[0]
        self.assertEqual(check[0],'MISMATCH');self.assertLess(check[1],0.363)
        daily=self.ok(self.client.get('/api/v1/attendance-management/daily',headers=self.headers()))
        mine=next(r for r in daily['records'] if r['employee_id']==self.person['id']);self.assertEqual(mine['face']['result'],'MISMATCH')
        _,own=self.hr()
        self.assertEqual(self.api('POST','/face/checks/'+row['id']+'/review',{'note':'Spoke to employee'},self.token).status_code,403)
        self.assertIsNotNone(self.ok(self.api('POST','/face/checks/'+row['id']+'/review',{'note':'Spoke to employee'},own))['reviewed_at'])
        self.assertEqual(self.api('POST','/face/checks/'+row['id']+'/review',{},own).status_code,409)

    def test_face_match_ok_and_data_deleted_on_withdraw_and_relieving(self):
        self.consent();self.reference();self.ok(self.api('PUT','/settings/face',{'enabled':True,'strictness':'STRICT'}))
        from app import face
        from app.db import database
        import numpy as np
        with patch.object(face,'signature',lambda data:np.array([1.0,0.05,0.0],dtype='float32')):
            row=self.punch()
            with database() as conn:face.run_pass(conn)
        self.assertEqual(self.execute('SELECT result FROM face_checks WHERE attendance_id=%s',(row['id'],))[0][0],'MATCH')
        self.ok(self.api('POST','/face/me/withdraw',{},self.token))
        self.assertEqual(self.execute('SELECT count(*) FROM face_references')[0][0],0)
        self.assertIsNotNone(self.execute('SELECT withdrawn_at FROM face_consents')[0][0])
        self.consent();self.reference()
        with database() as conn:face.erase(conn,self.person['id'],'RELIEVED')
        self.assertEqual(self.execute('SELECT count(*) FROM face_references')[0][0],0)
        self.assertEqual(self.execute("SELECT withdrawn_reason FROM face_consents ORDER BY consented_at DESC LIMIT 1")[0][0],'RELIEVED')
        self.assertIn('erase(conn, employee_id','\n'.join(Path(__file__).resolve().parents[1].joinpath('app/documents.py').read_text().splitlines()))

@unittest.skipUnless(Path(os.environ.get('FACE_MODEL_DIR','/srv/models'),'face_recognition_sface_2021dec.onnx').is_file(),'Face model files not installed')
class FaceModelTests(unittest.TestCase):
    def test_models_load_and_blank_image_has_no_face(self):
        from app import face
        self.assertIsNone(face.signature(png('white')))

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class ReimbursementTests(unittest.TestCase):
    setUp=m8.Module8Tests.setUp;execute=m8.Module8Tests.execute;login=m8.Module8Tests.login;headers=m8.Module8Tests.headers
    branch=m8.Module8Tests.branch;create=m8.Module8Tests.create;post=m8.Module8Tests.post;get=m8.Module8Tests.get
    rate=m8.Module8Tests.rate;generate=m8.Module8Tests.generate;command=m8.Module8Tests.command

    def claim(self,status='APPROVED',amount='250.00',day=date(2026,1,31)):
        id=uuid4()
        self.execute("INSERT INTO expense_claims(id,employee_id,branch_id,claim_date,category,amount,bill_mime,bill_content,bill_sha256,status,request_key,fingerprint) VALUES(%s,%s,%s,%s,'TRAVEL',%s,'image/jpeg','\\x00','x',%s,%s,'t')",(id,self.employee,self.a,day,amount,status,uuid4()))
        return str(id)

    def test_approved_claims_are_paid_with_salary_and_paid_month_locks_claims(self):
        self.rate();self.claim();self.claim(status='REJECTED',amount='999.00');pending=self.claim(status='PENDING',amount='50.00')
        row=self.generate()
        self.assertEqual(row['earnings'],'800.00');self.assertEqual(row['final_amount'],'1050.00')
        self.assertEqual(row['snapshot']['reimbursement_total'],'250.00');self.assertEqual(len(row['snapshot']['reimbursements']),1)
        summary=self.get(period='2026-01-01',summary='true').json();self.assertEqual(summary['records'][0]['reimbursement'],'250.00')
        approved=self.command(row,'approve');self.assertEqual(approved.status_code,200,approved.text)
        paid=self.command(approved.json(),'paid',confirm_payment=True);self.assertEqual(paid.status_code,200,paid.text)
        r=self.client.post('/api/v1/expenses/'+pending+'/approve',headers=self.headers(),json={})
        self.assertEqual(r.status_code,409,r.text)
        from pypdf import PdfReader
        pdf=self.client.get('/api/v1/payroll/'+row['id']+'/payslip.pdf',headers=self.headers()).content
        self.assertIn('Expense reimbursement',''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages))

if __name__=='__main__':unittest.main()
