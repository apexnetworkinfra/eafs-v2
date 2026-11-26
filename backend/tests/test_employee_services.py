"""Focused real PostgreSQL coverage for admin employee service navigation/export."""
import io,os,unittest
from uuid import uuid4
from pathlib import Path
from unittest.mock import patch
from pypdf import PdfReader
import test_tasks as fixtures

@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'),'Real PostgreSQL required')
class EmployeeServiceTests(unittest.TestCase):
    execute=fixtures.TaskTests.execute;login=fixtures.TaskTests.login;headers=fixtures.TaskTests.headers
    create=fixtures.TaskTests.create;update=fixtures.TaskTests.update;post=fixtures.TaskTests.post
    call=fixtures.TaskTests.call;accept=fixtures.TaskTests.accept
    branch=__import__('test_identity').IdentityTests.branch

    def setUp(self):fixtures.TaskTests.setUp(self)
    def services(self,person=None,token=None,**params):
        return self.client.get('/api/v1/tasks',headers=self.headers(token),params={'employee_id':(person or self.lead)['id'],**params})
    def pdf(self,person=None,token=None,**params):
        return self.client.get('/api/v1/employees/'+(person or self.lead)['id']+'/service-summary.pdf',headers=self.headers(token),params=params)

    def test_admin_only_directory_filter_export(self):
        self.call()
        self.assertEqual(self.services(token=self.lead_token).status_code,403)
        self.assertEqual(self.pdf(token=self.lead_token).status_code,403)
        self.assertEqual(self.client.get('/api/v1/employees',headers=self.headers(self.lead_token)).status_code,403)
        self.assertEqual(self.client.get('/api/v1/employees/'+self.lead['id']+'/service-summary.pdf').status_code,401)
        self.assertEqual(self.pdf({'id':str(uuid4())}).status_code,404)

    def test_filter_history_roles_and_no_duplicate_calls(self):
        call=self.call();self.accept(call)
        self.post('/'+call['id']+'/work',self.work,self.lead_token)
        self.assertEqual(self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'supporting_engineers':[self.support['id']],'reason':'Synthetic handover'}).status_code,200)
        rows=self.services().json();self.assertEqual([r['id'] for r in rows],[call['id']])
        self.assertEqual(rows[0]['employee_participation'][0]['responsibility'],'LEAD')
        self.assertIsNotNone(rows[0]['employee_participation'][0]['ended_at'])
        support=self.services(self.support).json()[0]['employee_participation']
        self.assertTrue(all(a['responsibility']=='SUPPORT' for a in support));self.assertEqual(len(support),2)
        self.assertEqual(len(self.services(self.support).json()),1)

    def test_complete_directory_and_zero_service_employee(self):
        self.update(self.outsider,active=False)
        rows=self.client.get('/api/v1/employees',headers=self.headers()).json()
        self.assertIn(self.outsider['id'],[r['id'] for r in rows])
        self.assertEqual(self.services(self.outsider).json(),[])
        response=self.pdf(self.outsider);self.assertEqual(response.status_code,200)
        self.assertIn('No services assigned',PdfReader(io.BytesIO(response.content)).pages[0].extract_text())

    def test_search_status_date_and_pagination(self):
        a=self.call(hospital_site='Demo North');b=self.call(hospital_site='Demo West')
        self.accept(b);self.post('/'+b['id']+'/work',{**self.work,'on_hold':True,'pending_issues':'Check','on_hold_reason':'Follow up'},self.lead_token)
        self.assertEqual([r['id'] for r in self.services(q='North').json()],[a['id']])
        self.assertEqual([r['id'] for r in self.services(state='ON_HOLD').json()],[b['id']])
        first=self.services(limit=1).json();second=self.services(limit=1,offset=1).json()
        self.assertEqual(len(first),1);self.assertEqual(len(second),1);self.assertNotEqual(first[0]['id'],second[0]['id'])
        self.assertEqual(self.services(q='%').json(),[])
        self.assertEqual(self.services(start='2026-10-22').json(),[])
        self.assertEqual(self.services(start='2026-10-23',end='2026-10-21').status_code,422)
        self.assertEqual(self.pdf(start='2026-10-23',end='2026-10-21').status_code,422)

    def test_pdf_employee_work_only_history_and_page_numbers(self):
        self.execute("UPDATE employees SET name='Synthetic Demo Engineer',home_branch='Demo North' WHERE id=%s",(self.lead['id'],))
        self.execute("UPDATE branches SET name='Demo North' WHERE id=%s",(self.lead['branch_id'],))
        call=self.call();self.accept(call);self.accept(call,self.support_token)
        self.post('/'+call['id']+'/work',{**self.work,'work_performed':'Employee work '+('Verified roller and scan feed. '*200)},self.lead_token)
        self.post('/'+call['id']+'/work',{**self.work,'work_performed':'OTHER ENGINEER PRIVATE CONTRIBUTION'},self.support_token)
        self.post('/'+call['id']+'/reassign',{'lead_engineer':self.outsider['id'],'reason':'Synthetic handover'})
        response=self.pdf(start='2026-10-01',end='2026-10-31');self.assertEqual(response.status_code,200,response.text[:100] if response.status_code!=200 else '')
        pages=PdfReader(io.BytesIO(response.content)).pages;text='\n'.join(p.extract_text() for p in pages)
        for value in ('Employee Service Summary','Synthetic Demo Engineer',self.lead['id'],'Demo North',call['call_number'],'Employee work','Historical assignment','2026-10-01','2026-10-31','Lead engineer'):
            self.assertIn(value,text)
        self.assertNotIn('OTHER ENGINEER PRIVATE CONTRIBUTION',text)
        self.assertGreater(len(pages),1)
        for i,page in enumerate(pages,1):self.assertIn(f'Page {i}',page.extract_text())
        self.assertEqual(response.headers['cache-control'],'no-store')
        if os.environ.get('EAFS_DEMO_SAMPLE_PATH'):Path(os.environ['EAFS_DEMO_SAMPLE_PATH']).write_bytes(response.content)

    def test_pdf_failure_is_safe_and_retryable(self):
        with patch('app.report_pdf.generate_employee_summary',side_effect=OSError('private path and secret')):
            response=self.pdf();self.assertEqual(response.status_code,503)
            self.assertNotIn('private path',response.text);self.assertIn('retry',response.text.lower())
        self.assertEqual(self.pdf().status_code,200)
