import os
import unittest
from datetime import date

import test_attendance as base


@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"), "Real PostgreSQL test URL required")
class AnnouncementsAndBirthdays(unittest.TestCase):
    setUp = base.AttendanceTests.setUp
    execute = base.AttendanceTests.execute
    login = base.AttendanceTests.login
    headers = base.AttendanceTests.headers
    create = base.AttendanceTests.create
    update = base.AttendanceTests.update
    branch = base.AttendanceTests.branch
    post = base.AttendanceTests.post

    def inbox(self, token):
        r = self.client.get('/api/v1/notifications', headers=self.headers(token))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['records']

    def test_announcement_reaches_everyone_and_admin_only(self):
        r = self.client.post('/api/v1/announcements', headers=self.headers(), json={'title': 'Team meeting Friday', 'body': '4 pm, main office', 'category': 'EVENT'})
        self.assertEqual(r.status_code, 201, r.text)
        feed = self.client.get('/api/v1/announcements', headers=self.headers(self.token)).json()
        self.assertEqual(feed[0]['title'], 'Team meeting Friday')
        self.assertIn('Team meeting Friday', [n['message'] for n in self.inbox(self.token)])
        denied = self.client.post('/api/v1/announcements', headers=self.headers(self.token), json={'title': 'Nope'})
        self.assertEqual(denied.status_code, 403)
        gone = self.client.delete(f"/api/v1/announcements/{r.json()['id']}", headers=self.headers())
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertEqual(self.client.get('/api/v1/announcements', headers=self.headers(self.token)).json(), [])

    def test_birthday_wish_and_team_notice(self):
        today = self.execute("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date")[0][0]
        r = self.client.put(f"/api/v1/employees/{self.person['id']}/birth-date", headers=self.headers(), json={'date_of_birth': date(1996, today.month, today.day).isoformat()})
        self.assertEqual(r.status_code, 200, r.text)
        home = self.client.get('/api/v1/announcements/home', headers=self.headers(self.token)).json()
        self.assertTrue(home['my_birthday'])
        self.assertTrue(any(n['kind'] == 'BIRTHDAY_WISH' for n in self.inbox(self.token)))
        self.assertTrue(any(n['kind'] == 'BIRTHDAY_TODAY' for n in self.inbox(None)))
        # Once per year only.
        self.client.get('/api/v1/announcements/home', headers=self.headers(self.token))
        self.assertEqual(sum(n['kind'] == 'BIRTHDAY_WISH' for n in self.inbox(self.token)), 1)
        self.assertEqual(self.client.put(f"/api/v1/employees/{self.person['id']}/birth-date", headers=self.headers(self.token), json={'date_of_birth': None}).status_code, 403)

    def test_india_holiday_import_and_announcement(self):
        presets = self.client.get('/api/v1/shifts/holidays/presets?year=2027', headers=self.headers()).json()
        self.assertEqual(len(presets), 16)
        r = self.client.post('/api/v1/shifts/holidays/import', headers=self.headers(), json={'year': 2027})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['added'], 16)
        again = self.client.post('/api/v1/shifts/holidays/import', headers=self.headers(), json={'year': 2027}).json()
        self.assertEqual(again, {'added': 0, 'skipped': 16})
        feed = self.client.get('/api/v1/announcements', headers=self.headers(self.token)).json()
        self.assertEqual([a['title'] for a in feed if a['category'] == 'HOLIDAY'], ['Holiday list 2027'])
        holidays = self.client.get('/api/v1/shifts/holidays?start=2027-01-01&end=2027-12-31', headers=self.headers(self.token)).json()
        self.assertIn('Diwali (Deepavali)', [h['name'] for h in holidays])
