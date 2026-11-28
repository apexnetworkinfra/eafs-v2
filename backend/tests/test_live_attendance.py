import os
import unittest
from unittest.mock import patch

import test_attendance as base
from app.attendance_management import day_status, distance_m
from datetime import date, datetime, timedelta, timezone


class DayStatusRules(unittest.TestCase):
    """Locked rule: no fixed hours; >= 8 h Present, >= 4.5 h Half day, else Short day."""
    day = date(2026, 11, 25)
    today = date(2026, 11, 27)

    def status(self, **row):
        return day_status({'source': 'NONE', 'state': None, 'day_off': None, **row}, self.day, self.today, None)

    def test_hours(self):
        self.assertEqual(self.status(source='PUNCH', state='COMPLETED', working_duration_seconds=8 * 3600), 'PRESENT')
        self.assertEqual(self.status(source='PUNCH', state='COMPLETED', working_duration_seconds=5 * 3600), 'HALF_DAY')
        self.assertEqual(self.status(source='PUNCH', state='COMPLETED', working_duration_seconds=3 * 3600), 'SHORT_DAY')

    def test_absent_off_and_incomplete(self):
        self.assertEqual(self.status(), 'ABSENT')
        self.assertEqual(self.status(day_off={'kind': 'WEEKLY_OFF'}), 'OFF')
        self.assertEqual(self.status(source='PUNCH', state='COMPLETED', day_off={'kind': 'HOLIDAY'}), 'OFF_DAY_WORK')
        self.assertEqual(self.status(source='PUNCH', state='OPEN'), 'INCOMPLETE')
        self.assertEqual(day_status({'source': 'NONE', 'state': None, 'day_off': None}, self.today, self.today, None), 'NOT_PUNCHED_IN')
        self.assertEqual(self.status(source='MANUAL', manual_status='LEAVE'), 'ON_LEAVE')

    def test_distance(self):
        self.assertEqual(distance_m(12.5, 77.5, 12.5, 77.5), 0)
        self.assertTrue(1050 < distance_m(12.5, 77.5, 12.5, 77.51) < 1110)


@unittest.skipUnless(os.environ.get("EAFS_TEST_DATABASE_URL"), "Real PostgreSQL test URL required")
class LiveAttendanceApi(unittest.TestCase):
    setUp = base.AttendanceTests.setUp
    execute = base.AttendanceTests.execute
    login = base.AttendanceTests.login
    headers = base.AttendanceTests.headers
    create = base.AttendanceTests.create
    update = base.AttendanceTests.update
    branch = base.AttendanceTests.branch
    post = base.AttendanceTests.post
    photo = base.AttendanceTests.photo
    punch = base.AttendanceTests.punch

    def test_out_of_range_is_allowed_and_flagged(self):
        branch_id = self.execute('SELECT branch_id FROM employees WHERE id=%s', (self.person['id'],))[0][0]
        r = self.client.put(f'/api/v1/branches/{branch_id}/geofence', headers=self.headers(),
                            json={'latitude': 12.5, 'longitude': 77.51, 'geofence_m': 150})
        self.assertEqual(r.status_code, 200, r.text)
        self.punch()  # 12.5, 77.5 is about 1.1 km away: still accepted
        data = self.client.get('/api/v1/attendance-management/daily', headers=self.headers()).json()
        row = next(x for x in data['records'] if x['employee_id'] == self.person['id'])
        self.assertTrue(row['out_of_range'])
        self.assertGreater(row['distance_m'], 1000)
        self.assertIn(row['day_status'], ('WORKING', 'OFF_DAY_WORK'))  # OFF_DAY_WORK when the suite runs on a Sunday
        self.assertEqual(data['summary']['live']['OUT_OF_RANGE'], 1)
        only = self.client.get('/api/v1/attendance-management/daily', headers=self.headers(), params={'status': 'OUT_OF_RANGE'}).json()
        self.assertEqual([x['employee_id'] for x in only['records']], [self.person['id']])

    def test_geofence_is_manager_only(self):
        branch_id = self.execute('SELECT branch_id FROM employees WHERE id=%s', (self.person['id'],))[0][0]
        r = self.client.put(f'/api/v1/branches/{branch_id}/geofence', headers=self.headers(self.token),
                            json={'latitude': 12.5, 'longitude': 77.5})
        self.assertEqual(r.status_code, 403)

    def test_punch_out_too_soon(self):
        row = self.punch()
        with patch.dict(os.environ, {'PUNCH_OUT_MIN_SECONDS': '300'}):
            r = self.post(f"/{row['id']}/punch-out", {'location': self.loc})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn('5 minutes', r.text)


    def test_location_rule_off_allows_punch_without_gps(self):
        pid = self.person['id']
        self.assertEqual(self.client.get(f'/api/v1/employees/{pid}/location-rule', headers=self.headers()).json()['rule'], 'OFFICE')
        photo = self.photo().json()['upload_id']
        refused = self.post('/punch-in', {'selfie_upload_id': photo})
        self.assertEqual(refused.status_code, 422, refused.text)
        r = self.client.put(f'/api/v1/employees/{pid}/location-rule', headers=self.headers(), json={'rule': 'OFF'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.get('/api/v1/attendance/me/current', headers=self.headers(self.token)).json()['location_rule'], 'OFF')
        punched = self.post('/punch-in', {'selfie_upload_id': self.photo().json()['upload_id'], 'place': 'Palayamkottai, Tirunelveli'})
        self.assertEqual(punched.status_code, 201, punched.text)
        body = punched.json()
        self.assertTrue(body['location_exempt'])
        self.assertEqual(body['in_place'], 'Palayamkottai, Tirunelveli')
        with patch.dict(os.environ, {'PUNCH_OUT_MIN_SECONDS': '0'}):
            out = self.post(f"/{body['id']}/punch-out", {})
        self.assertEqual(out.status_code, 200, out.text)
        self.assertTrue(self.execute("SELECT count(*) FROM audit_events WHERE action='LOCATION_RULE_OFFICE_TO_OFF'")[0][0] >= 1)

    def test_field_staff_are_never_out_of_range(self):
        pid = self.person['id']
        branch_id = self.execute('SELECT branch_id FROM employees WHERE id=%s', (pid,))[0][0]
        self.client.put(f'/api/v1/branches/{branch_id}/geofence', headers=self.headers(), json={'latitude': 12.5, 'longitude': 77.51})
        self.client.put(f'/api/v1/employees/{pid}/location-rule', headers=self.headers(), json={'rule': 'FIELD'})
        self.punch()
        data = self.client.get('/api/v1/attendance-management/daily', headers=self.headers()).json()
        row = next(x for x in data['records'] if x['employee_id'] == pid)
        self.assertFalse(row['out_of_range'])
        self.assertEqual(row['location_rule'], 'FIELD')

    def test_employee_cannot_change_location_rule(self):
        r = self.client.put(f"/api/v1/employees/{self.person['id']}/location-rule", headers=self.headers(self.token), json={'rule': 'OFF'})
        self.assertIn(r.status_code, (401, 403))


    def test_offline_punch_keeps_phone_time_and_flags_late_sync(self):
        captured = datetime.now(timezone.utc) - timedelta(hours=30)
        photo = self.photo().json()['upload_id']
        r = self.post('/punch-in', {'selfie_upload_id': photo, 'location': self.loc, 'captured_at': captured.isoformat()})
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertTrue(body['offline'])
        self.assertTrue(body['offline_review'])
        self.assertLess(abs(datetime.fromisoformat(body['punched_in_at']) - captured), timedelta(seconds=1))
        out = self.post(f"/{body['id']}/punch-out", {'location': self.loc, 'captured_at': (captured + timedelta(hours=8)).isoformat()})
        self.assertEqual(out.status_code, 200, out.text)
        self.assertEqual(out.json()['working_duration_seconds'], 8 * 3600)

    def test_offline_punch_limits(self):
        photo = self.photo().json()['upload_id']
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.assertEqual(self.post('/punch-in', {'selfie_upload_id': photo, 'location': self.loc, 'captured_at': future}).status_code, 422)
        old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        self.assertEqual(self.post('/punch-in', {'selfie_upload_id': photo, 'location': self.loc, 'captured_at': old}).status_code, 422)


if __name__ == '__main__':
    unittest.main()
