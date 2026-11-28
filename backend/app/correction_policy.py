"""Shared attendance-authority and future payroll locking contract. No salary API."""
from datetime import date,datetime
import os
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from .attendance_policy import micros

def organization_today(conn):
    zone=os.environ.get('ORGANIZATION_TIMEZONE',os.environ.get('ATTENDANCE_TIMEZONE','Asia/Kolkata'))
    try:return conn.execute('SELECT clock_timestamp() AS t').fetchone()['t'].astimezone(ZoneInfo(zone)).date()
    except (ValueError,KeyError):raise HTTPException(503,'Organization timezone is not configured correctly')

def unpaid_period(conn,employee,day):
    # Module 8 must acquire identity lock, employee lock, then this SAME lock before
    # checking authoritative attendance or marking Paid, within one transaction.
    conn.execute('SELECT id FROM employees WHERE id=%s FOR UPDATE',(employee,))
    period=day.replace(day=1)
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('eafs:payroll:'+str(employee)+':'+str(period),))
    row=conn.execute('SELECT paid_at FROM payroll_period_locks WHERE employee_id=%s AND period=%s FOR UPDATE',(employee,period)).fetchone()
    if row and row['paid_at']:raise HTTPException(409,'Salary period is Paid; attendance changes are locked')
    return period

def latest(conn,employee,day):
    return conn.execute('SELECT * FROM effective_attendance_adjustments WHERE employee_id=%s AND attendance_date=%s',(employee,day)).fetchone()

def overlay(row,adjustment):
    if not adjustment:return row
    row['original_attendance']={key:row.get(key) for key in ('state','punched_in_at','punched_out_at','working_duration_microseconds','payable_duration_microseconds','late_status')}
    data=dict(adjustment['new_state'])
    for k in ('punched_in_at','punched_out_at','shift_start_at','shift_end_at'):
        if data.get(k):data[k]=datetime.fromisoformat(data[k])
    row.update(data);row.update(correction_id=adjustment['id'],correction_applied_at=adjustment['created_at'],administratively_corrected=True,source='CORRECTION')
    return row

def no_adjustment(conn,employee,day):
    unpaid_period(conn,employee,day)
    if latest(conn,employee,day):raise HTTPException(409,'An approved correction exists; use Attendance Corrections to revise it')

def branch_on(conn,employee,day):
    # Capture/manual evidence wins over a current employee branch after transfers.
    values=conn.execute("""SELECT branch_id FROM attendance WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%s
      UNION SELECT branch_id FROM attendance_manual WHERE employee_id=%s AND attendance_date=%s
      UNION SELECT branch_id FROM attendance_adjustments WHERE employee_id=%s AND attendance_date=%s""",(employee,day,employee,day,employee,day)).fetchall()
    if not values:values=conn.execute('SELECT branch_id FROM attendance_shift_assignments WHERE employee_id=%s AND attendance_date=%s',(employee,day)).fetchall()
    if values:
        ids={r['branch_id'] for r in values}
        if len(ids)!=1 or None in ids:raise HTTPException(409,'Historical branch association is ambiguous; reconciliation required')
        return next(iter(ids))
    # Branch transfers (Step 7) keep date-effective history: the branch on a date is the
    # latest transfer on or before it, else the branch the first transfer moved away from.
    moves=conn.execute('SELECT from_branch_id,to_branch_id,effective_from FROM branch_transfers WHERE employee_id=%s AND cancelled_at IS NULL ORDER BY effective_from',(employee,)).fetchall()
    if moves:
        past=[m for m in moves if m['effective_from']<=day]
        return past[-1]['to_branch_id'] if past else moves[0]['from_branch_id']
    row=conn.execute('SELECT branch_id FROM employees WHERE id=%s',(employee,)).fetchone()
    if not row or not row['branch_id']:raise HTTPException(409,'Verified employee branch association is required')
    return row['branch_id']
