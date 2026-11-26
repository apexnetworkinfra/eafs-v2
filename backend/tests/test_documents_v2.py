"""v2 Phase 1: journey, document vault, relieving letters and public verification (real PostgreSQL)."""
import io
import os
import unittest
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from pypdf import PdfReader

import test_identity as f


def today():
    return datetime.now(ZoneInfo('Asia/Kolkata')).date()


@unittest.skipUnless(os.environ.get('EAFS_TEST_DATABASE_URL'), 'Real PostgreSQL required')
class DocumentsV2Tests(unittest.TestCase):
    execute = f.IdentityTests.execute
    login = f.IdentityTests.login
    headers = f.IdentityTests.headers
    branch = f.IdentityTests.branch
    create = f.IdentityTests.create

    def setUp(self):
        f.IdentityTests.setUp(self)
        self.north = self.branch('North')
        self.south = self.branch('South')
        self.emp = self.create('ravi@example.test', branch_id=self.north)
        self.code = 'EAF' + uuid4().hex[:6].upper()
        self.execute('UPDATE employees SET employee_code=%s WHERE id=%s', (self.code, self.emp['id']))
        self.emp_token = self.login(self.code, self.password)
        self.sign(self.north)

    def sign(self, branch, name='Arun Prakash', title='Branch Manager', token=None):
        return self.client.put(f'/api/v2/branches/{branch}/letter-signatory', headers=self.headers(token),
                               json={'name': name, 'title': title})

    # ------------------------------------------------------------ helpers
    def body(self, **changes):
        day = str(today())
        data = {'resignation_date': day, 'last_working_day': day, 'reason': 'RESIGNED',
                'checklist': {'id_card_returned': True, 'assets_returned': True, 'handover_completed': True},
                'final_salary_not_applicable': True}
        data.update(changes)
        return data

    def relieve(self, token=None, employee=None, **changes):
        return self.client.post(f"/api/v2/employees/{employee or self.emp['id']}/relieve",
                                headers=self.headers(token), json=self.body(**changes))

    def hr(self, branch):
        person = self.create(f'hr-{uuid4().hex[:6]}@example.test', 'LOCATION_ADMIN', branch_id=branch)
        return self.login(person['email'], self.password)

    def payroll(self, status='DRAFT', period=None):
        period = period or today().replace(day=1)
        paid = status == 'PAID'
        self.execute("INSERT INTO payrolls(employee_id,period,status,snapshot,source_hash,earnings,created_by,paid_at,paid_by) "
                     "VALUES(%s,%s,%s,'{}','test',0,%s,%s,%s)",
                     (self.emp['id'], period, status, self.admin_id, datetime.now(ZoneInfo('UTC')) if paid else None,
                      self.admin_id if paid else None))

    def submit_report(self):
        r = self.client.post('/api/v1/service-reports', headers={**self.headers(self.emp_token),
                             'Idempotency-Key': str(uuid4())},
                             json={'issue': 'AC not cooling', 'resolution': 'Cleaned coil', 'resolution_status': 'RESOLVED'})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    # ------------------------------------------------------------ relieving
    def test_manager_relieves_and_letters_are_generated(self):
        r = self.relieve()
        self.assertEqual(r.status_code, 201, r.text)
        data = r.json()
        kinds = sorted(d['kind'] for d in data['documents'])
        self.assertEqual(kinds, ['EXPERIENCE_LETTER', 'RELIEVING_LETTER'])
        self.assertEqual(data['relieving']['final_salary_status'], 'NOT_APPLICABLE')
        # Login is blocked and the old session is revoked.
        self.assertEqual(self.execute('SELECT active FROM employees WHERE id=%s', (self.emp['id'],))[0][0], False)
        self.assertEqual(self.client.get('/api/v1/auth/me', headers=self.headers(self.emp_token)).status_code, 401)
        failed = self.client.post('/api/v1/auth/login', json={'email': self.code, 'password': self.password})
        self.assertEqual(failed.status_code, 401)
        for doc in data['documents']:
            pdf = self.client.get(doc['download'], headers=self.headers())
            self.assertEqual(pdf.status_code, 200, pdf.text[:200])
            # File name is the document number only; the name is inside the page.
            self.assertIn(f'filename="{doc["number"]}.pdf"', pdf.headers['content-disposition'])
            self.assertNotIn('Employee', pdf.headers['content-disposition'])
            text = ''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
            self.assertIn('Employee', text)  # fixture name
            self.assertIn(self.code, text)
            self.assertIn(doc['number'], text)
        self.assertTrue(all(d['number'].startswith(('EAF-RL-', 'EAF-EL-')) for d in data['documents']))

    def test_relieving_twice_is_refused(self):
        self.assertEqual(self.relieve().status_code, 201)
        self.execute('UPDATE employees SET active=true WHERE id=%s', (self.emp['id'],))
        self.assertEqual(self.relieve().status_code, 409)

    def test_who_may_relieve(self):
        # Employees never; HR/Admin of another branch cannot even see the employee.
        self.assertEqual(self.relieve(token=self.emp_token).status_code, 403)
        self.assertEqual(self.relieve(token=self.hr(self.south)).status_code, 404)
        self.assertEqual(self.execute('SELECT count(*) FROM relievings')[0][0], 0)

    def test_branch_hr_relieves_own_branch_employee(self):
        r = self.relieve(token=self.hr(self.north))
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(len(r.json()['documents']), 2)

    def test_fixed_letter_wording_carries_name_and_designation(self):
        data = self.relieve().json()
        letter = next(d for d in data['documents'] if d['kind'] == 'EXPERIENCE_LETTER')
        pdf = self.client.get(letter['download'], headers=self.headers())
        text = ''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
        self.assertIn('conduct and performance were found to be good', text)
        self.assertIn('Employee', text)  # fixture name

    def test_letters_use_the_branch_signatory(self):
        self.sign(self.north, 'Meena Sundaram', 'Head Office Manager')
        data = self.relieve().json()
        pdf = self.client.get(data['documents'][0]['download'], headers=self.headers())
        text = ''.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
        self.assertIn('Meena Sundaram', text)
        self.assertIn('Head Office Manager', text)
        self.assertIn('Grazetech', text)

    def test_relieving_refused_without_branch_signatory(self):
        self.execute('UPDATE branches SET letter_signatory_name=NULL,letter_signatory_title=NULL WHERE id=%s',
                     (self.north,))
        r = self.relieve()
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn('signatory', r.text)
        self.assertEqual(self.execute('SELECT count(*) FROM relievings')[0][0], 0)

    def test_signatory_settings_permissions(self):
        hr_north = self.hr(self.north)
        self.assertEqual(self.sign(self.north, token=hr_north).status_code, 403)
        own = self.client.get(f'/api/v2/branches/{self.north}/letter-signatory', headers=self.headers(hr_north))
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()['name'], 'Arun Prakash')
        self.assertEqual(self.client.get(f'/api/v2/branches/{self.south}/letter-signatory',
                                         headers=self.headers(hr_north)).status_code, 404)
        self.assertEqual(self.client.get(f'/api/v2/branches/{self.north}/letter-signatory',
                                         headers=self.headers(self.emp_token)).status_code, 403)
        self.assertEqual(self.sign(self.north, name='').status_code, 422)

    def test_conduct_is_not_an_input(self):
        self.assertEqual(self.relieve(conduct='GOOD').status_code, 422)

    def test_validation_rules(self):
        self.assertEqual(self.relieve(checklist={'id_card_returned': True, 'assets_returned': False,
                                                 'handover_completed': True}).status_code, 422)
        future = str(today() + timedelta(days=3))
        self.assertEqual(self.relieve(last_working_day=future, resignation_date=future).status_code, 422)
        self.assertEqual(self.relieve(resignation_date=str(today()),
                                      last_working_day=str(today() - timedelta(days=1))).status_code, 422)
        self.assertEqual(self.relieve(final_salary_not_applicable=False).status_code, 409)
        self.assertEqual(self.execute('SELECT count(*) FROM generated_documents')[0][0], 0)

    def test_unpaid_salary_blocks_relieving(self):
        self.payroll('DRAFT')
        r = self.relieve()
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()['detail']['unpaid'][0]['status'], 'DRAFT')
        self.assertEqual(self.execute('SELECT active FROM employees WHERE id=%s', (self.emp['id'],))[0][0], True)

    def test_issued_documents_are_immutable(self):
        import psycopg
        self.assertEqual(self.relieve().status_code, 201)
        with self.assertRaises(psycopg.errors.RaiseException):
            self.execute("UPDATE generated_documents SET number='EAF-RL-1999-0001'")
        with self.assertRaises(psycopg.errors.RaiseException):
            self.execute('DELETE FROM relievings')

    # ------------------------------------------------------------ verification
    def test_public_verification_shows_no_personal_data(self):
        self.relieve()
        token = self.execute("SELECT verify_token FROM generated_documents WHERE kind='RELIEVING_LETTER'")[0][0]
        r = self.client.get(f'/api/v2/verify/{token}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['valid'], True)
        self.assertEqual(r.json()['document_type'], 'Relieving letter')
        self.assertNotIn('Employee', r.text)
        self.assertNotIn(self.code, r.text)
        html = self.client.get(f'/api/v2/verify/{token}', headers={'Accept': 'text/html'})
        self.assertIn('Genuine document', html.text)
        missing = self.client.get('/api/v2/verify/' + 'A' * 43)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json(), {'valid': False})
        self.assertEqual(self.client.get('/api/v2/verify/short').status_code, 422)

    # ------------------------------------------------------------ vault and journey
    def test_document_vault_scoping(self):
        report = self.submit_report()
        self.payroll('PAID')  # visible to Manager and the employee, never to HR
        path = f"/api/v2/employees/{self.emp['id']}/documents"
        manager = self.client.get(path, headers=self.headers())
        self.assertEqual(manager.status_code, 200, manager.text)
        refs = [d['number'] for d in manager.json()['records'] if d['category'] == 'SERVICE']
        self.assertIn(report['reference'], refs)
        own = self.client.get(path, headers=self.headers(self.emp_token))
        self.assertEqual(own.status_code, 200)
        hr_own = self.client.get(path, headers=self.headers(self.hr(self.north))).json()['records']
        self.assertNotIn('PAYROLL', {d['category'] for d in hr_own})
        self.assertEqual(self.client.get(path, headers=self.headers(self.hr(self.south))).status_code, 404)
        other = self.create('other@example.test', branch_id=self.south)
        other_token = self.login(other['email'], self.password)
        self.assertEqual(self.client.get(path, headers=self.headers(other_token)).status_code, 404)
        only_service = self.client.get(path, headers=self.headers(), params={'category': 'SERVICE'}).json()['records']
        self.assertTrue(only_service and all(d['category'] == 'SERVICE' for d in only_service))

    def test_timeline_after_relieving(self):
        self.relieve()
        r = self.client.get(f"/api/v2/employees/{self.emp['id']}/timeline", headers=self.headers())
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data['employee']['status'], 'RELIEVED')
        self.assertEqual([e['kind'] for e in data['events']][-1], 'RELIEVED')
        self.assertEqual(len(data['events'][-1]['documents']), 2)
        self.assertEqual(self.client.get(f"/api/v2/employees/{self.emp['id']}/timeline",
                                         headers=self.headers(self.hr(self.south))).status_code, 404)

    def test_generated_download_scoped(self):
        doc = self.relieve().json()['documents'][0]
        self.assertEqual(self.client.get(doc['download'], headers=self.headers(self.hr(self.south))).status_code, 404)
        self.assertEqual(self.client.get(doc['download'], headers=self.headers(self.hr(self.north))).status_code, 200)


if __name__ == '__main__':
    unittest.main()
