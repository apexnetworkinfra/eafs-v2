import os
from datetime import timedelta
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from fastapi import HTTPException

def timezone_for(conn,branch_id):
    row=conn.execute('SELECT attendance_timezone FROM branches WHERE id=%s',(branch_id,)).fetchone()
    zone=(row or {}).get('attendance_timezone') or os.environ.get('ATTENDANCE_TIMEZONE',os.environ.get('DASHBOARD_TIMEZONE','Asia/Kolkata'))
    try:ZoneInfo(zone)
    except (ValueError,ZoneInfoNotFoundError):raise HTTPException(503,'Attendance timezone is not configured correctly')
    return zone

def server_clock(conn):return conn.execute('SELECT clock_timestamp() AS stamp').fetchone()['stamp']
def assigned_shift(conn,employee_id,day,branch_id):
    return conn.execute('SELECT label,starts_at,ends_at FROM attendance_shift_assignments WHERE active AND employee_id=%s AND attendance_date=%s AND (branch_id IS NULL OR branch_id=%s)',(employee_id,day,branch_id)).fetchone()
def micros(delta):return (delta.days*86400+delta.seconds)*1000000+delta.microseconds

def enrich(row):
    closed=row.get('punched_out_at') is not None
    us=micros(row['punched_out_at']-row['punched_in_at']) if closed else None
    row.update(working_duration_microseconds=us,payable_duration_microseconds=min(us,28800000000) if us is not None else None,
        working_duration_seconds=us/1000000 if us is not None else None,payable_duration_seconds=min(us,28800000000)/1000000 if us is not None else None,
        late_status='SHIFT_NOT_ASSIGNED' if not row.get('shift_start_at') else 'LATE' if row['punched_in_at']>row['shift_start_at'] else 'ON_TIME')
    return row


def attendance_shift_day(conn,employee_id,stamp,zone,branch_id):
    """A first punch after midnight belongs to an active previous-day overnight shift.
    No attendance timestamp or existing interpretation is changed by this lookup.
    """
    day=stamp.astimezone(ZoneInfo(zone)).date()
    previous=conn.execute("""SELECT attendance_date FROM attendance_shift_assignments
      WHERE active AND employee_id=%s AND attendance_date=%s
      AND (branch_id IS NULL OR branch_id=%s) AND starts_at<=%s AND ends_at>%s""",
      (employee_id,day-timedelta(days=1),branch_id,stamp,stamp)).fetchone()
    return previous['attendance_date'] if previous else day
