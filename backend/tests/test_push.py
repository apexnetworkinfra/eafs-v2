import json
import os
import unittest

import test_attendance as base


class FakeSender:
    def __init__(self, dead=()):
        self.sent = [];self.dead = set(dead)

    def send(self, token, title, body, data):
        self.sent.append((token, title, body, data['kind']))
        return token not in self.dead


@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"), "Real PostgreSQL test URL required")
class PushNotifications(unittest.TestCase):
    setUp = base.AttendanceTests.setUp
    execute = base.AttendanceTests.execute
    login = base.AttendanceTests.login
    headers = base.AttendanceTests.headers
    create = base.AttendanceTests.create
    update = base.AttendanceTests.update
    branch = base.AttendanceTests.branch
    post = base.AttendanceTests.post

    def test_registered_phone_gets_each_notification_once(self):
        from app.db import database
        from app.push import push_pending
        token = 'phone-token-' + 'x' * 40
        r = self.client.post('/api/v1/push/devices', headers=self.headers(self.token), json={'token': token, 'app': 'EMPLOYEE'})
        self.assertEqual(r.status_code, 200, r.text)
        self.client.post('/api/v1/announcements', headers=self.headers(), json={'title': 'Office closed early today'})
        sender = FakeSender()
        with database() as conn:
            push_pending(conn, sender)
        with database() as conn:
            push_pending(conn, sender)
        self.assertEqual([(s[1], s[2]) for s in sender.sent], [('Announcement', 'Office closed early today')])
        # Sign-out removes the phone.
        self.client.post('/api/v1/push/devices/remove', headers=self.headers(self.token), json={'token': token})
        self.assertEqual(self.execute('SELECT count(*) FROM push_devices')[0][0], 0)

    def test_dead_token_is_removed(self):
        from app.db import database
        from app.push import push_pending
        token = 'dead-token-' + 'y' * 40
        self.client.post('/api/v1/push/devices', headers=self.headers(self.token), json={'token': token})
        self.client.post('/api/v1/announcements', headers=self.headers(), json={'title': 'Hello'})
        with database() as conn:
            push_pending(conn, FakeSender(dead={token}))
        self.assertEqual(self.execute('SELECT count(*) FROM push_devices')[0][0], 0)

    def test_firebase_key_upload_is_manager_only_and_validated(self):
        bad = self.client.put('/api/v1/push/firebase', headers=self.headers(), json={'service_account': json.dumps({'type': 'user', 'x': 'y' * 100})})
        self.assertEqual(bad.status_code, 422)
        denied = self.client.put('/api/v1/push/firebase', headers=self.headers(self.token), json={'service_account': 'z' * 120})
        self.assertIn(denied.status_code, (403, 422))
        status = self.client.get('/api/v1/push/status', headers=self.headers()).json()
        self.assertFalse(status['configured'])
        self.assertEqual(self.client.get('/api/v1/push/status', headers=self.headers(self.token)).status_code, 403)
