import io
import os
import unittest
import uuid

from PIL import Image

import test_attendance as base


def jpeg():
    out = io.BytesIO();Image.new('RGB', (800, 1100), 'white').save(out, 'JPEG');return out.getvalue()


@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"), "Real PostgreSQL test URL required")
class ServiceReportV2(unittest.TestCase):
    setUp = base.AttendanceTests.setUp
    execute = base.AttendanceTests.execute
    login = base.AttendanceTests.login
    headers = base.AttendanceTests.headers
    create = base.AttendanceTests.create
    update = base.AttendanceTests.update
    branch = base.AttendanceTests.branch
    post = base.AttendanceTests.post

    def submit(self, token=None, **extra):
        body = {'issue': 'UPS battery alarm', 'resolution': 'Replaced 2 batteries', 'resolution_status': 'RESOLVED',
                'details': {'customer_name': 'Sunrise Hospital', 'call_type': 'BREAKDOWN', 'serial_number': 'AS22', 'time_in': '10:15', 'time_out': '12:40'}, **extra}
        r = self.client.post('/api/v1/service-reports', headers={**self.headers(token or self.token), 'Idempotency-Key': str(uuid.uuid4())}, json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_universal_report_and_one_page_pdf(self):
        row = self.submit()
        self.assertEqual(row['form_version'], 2)
        self.assertEqual(row['details']['customer_name'], 'Sunrise Hospital')
        pdf = self.client.get(f"/api/v1/service-reports/{row['id']}/pdf", headers=self.headers(self.token))
        self.assertEqual(pdf.status_code, 200, pdf.text)
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO(pdf.content)).pages), 1)
        bad = self.client.post('/api/v1/service-reports', headers={**self.headers(self.token), 'Idempotency-Key': str(uuid.uuid4())},
                               json={'issue': 'x', 'resolution': 'y', 'resolution_status': 'RESOLVED', 'details': {'customer_name': 'A', 'time_in': '25:00'}})
        self.assertEqual(bad.status_code, 422)

    def test_old_format_still_accepted(self):
        r = self.client.post('/api/v1/service-reports', headers={**self.headers(self.token), 'Idempotency-Key': str(uuid.uuid4())},
                             json={'issue': 'a', 'resolution': 'b', 'resolution_status': 'NOT_RESOLVED'})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()['form_version'], 1)

    def test_signed_copy_named_after_engineer(self):
        row = self.submit()
        r = self.client.post(f"/api/v1/service-reports/{row['id']}/signed-copy", headers={**self.headers(self.token), 'Content-Type': 'image/jpeg'}, content=jpeg())
        self.assertEqual(r.status_code, 201, r.text)
        name = r.json()['file_name']
        self.assertTrue(name.endswith(f"_{row['reference'].replace('-', '_')}_signed.jpg"), name)
        self.assertIn(row['employee_name'].split()[0], name)
        copies = self.client.get(f"/api/v1/service-reports/{row['id']}/signed-copies", headers=self.headers()).json()
        self.assertEqual(len(copies), 1)
        f = self.client.get(f"/api/v1/service-reports/{row['id']}/signed-copies/{copies[0]['id']}", headers=self.headers())
        self.assertEqual(f.status_code, 200)
        self.assertIn(name, f.headers['content-disposition'])
        # Admins cannot upload on the engineer's behalf; text files are refused.
        self.assertEqual(self.client.post(f"/api/v1/service-reports/{row['id']}/signed-copy", headers={**self.headers(), 'Content-Type': 'image/jpeg'}, content=jpeg()).status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/service-reports/{row['id']}/signed-copy", headers={**self.headers(self.token), 'Content-Type': 'text/plain'}, content=b'hello').status_code, 415)
