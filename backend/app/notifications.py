"""Durable own inbox. No sensitive preview text, arbitrary URLs or client timestamps."""
from uuid import UUID
from datetime import timedelta
from fastapi import APIRouter,Depends,Query,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee
from .tasks import live
from .announcements import ensure_birthdays
from .attendance_policy import server_clock
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
router=APIRouter(prefix='/api/v1/notifications',tags=['notifications'])

def visible(actor):
    return "recipient_id=%s AND ((audience='EMPLOYEE' AND %s='EMPLOYEE') OR (audience='MANAGEMENT' AND (%s='MANAGER' OR %s='LOCATION_ADMIN' AND branch_id=%s)))",(actor['id'],actor['role'],actor['role'],actor['role'],actor['branch_id'])

def reminders(conn,employee=None):
    stamp=server_clock(conn)
    rows=conn.execute("""SELECT s.*,e.branch_id AS current_branch FROM attendance_shift_assignments s JOIN employees e ON e.id=s.employee_id
     WHERE s.active AND e.active AND e.role='EMPLOYEE' AND s.branch_id=e.branch_id AND (%s::uuid IS NULL OR s.employee_id=%s)
     AND s.starts_at<=%s AND s.ends_at>%s ORDER BY s.id""",(employee,employee,stamp+timedelta(minutes=5),stamp)).fetchall()
    for row in rows:
        # No stale historical reminders; overnight shifts use their assignment date.
        try:
            zone=ZoneInfo(row['timezone'])
            if row['starts_at'].astimezone(zone).date()!=row['attendance_date'] or abs((row['attendance_date']-stamp.astimezone(zone).date()).days)>1:continue
        except (TypeError,ValueError,ZoneInfoNotFoundError):continue
        worked=conn.execute('SELECT 1 FROM payroll_authoritative_attendance WHERE employee_id=%s AND attendance_date=%s',(row['employee_id'],row['attendance_date'])).fetchone()
        if worked:continue
        kind='SHIFT_UPCOMING' if stamp<row['starts_at'] else 'MISSED_PUNCH_IN'
        conn.execute("SELECT notify_user(%s,%s,%s,'Attendance',%s,'EMPLOYEE',%s,%s)",(row['employee_id'],kind,row['id'],f"reminder:{row['id']}:{row['revision']}:{kind}",row['branch_id'],stamp))


def public(conn,row):
    kind=row['kind'];message={
     'CORRECTION_REVIEW_REQUIRED':'An attendance correction requires review.',
     'CORRECTION_RESUBMITTED':'A rejected attendance correction was resubmitted.',
     'CORRECTION_APPROVED':'Your attendance correction was approved.',
     'CORRECTION_REJECTED':'Your attendance correction was rejected.',
     'LEGACY_APPROVAL_REQUIRED':'A legacy service report requires your decision.',
     'SERVICE_REPORT_SUBMITTED':'A service report was submitted. No approval is required.',
     'SHIFT_UPCOMING':'Your scheduled shift is approaching. Review attendance.',
     'MISSED_PUNCH_IN':'No attendance is recorded for your current scheduled shift. Review attendance.',
     'PAYSLIP_AVAILABLE':'Your Paid payslip is available.',
     'TASK_REPORT_APPROVED':'A legacy service report was approved.',
     'TASK_REPORT_REJECTED':'A legacy service report was rejected.',
     'HOLIDAY_CHANGED':'The holiday calendar was updated.',
     'ANNOUNCEMENT':'New announcement.',
     'LEAVE_SUBMITTED':'A leave request needs your decision.',
     'EXPENSE_SUBMITTED':'An expense claim needs your decision.',
     'EXPENSE_APPROVED':'Your expense claim was approved.',
     'EXPENSE_REJECTED':'Your expense claim was rejected.',
     'EXPENSE_CANCELLED':'Your expense claim was cancelled.',
     'LEAVE_APPROVED':'Your leave request was approved.',
     'LEAVE_REJECTED':'Your leave request was rejected.',
     'LEAVE_CANCELLED':'Your leave request was cancelled.',
    }.get(kind,'A workflow or schedule update is available.')
    if kind=='PAYSLIP_AVAILABLE':
        period=conn.execute("SELECT period FROM payrolls WHERE id=%s AND employee_id=%s AND status='PAID'",(row['reference_id'],row['recipient_id'])).fetchone()
        if period:message='Payslip available for '+period['period'].strftime('%B %Y')+'.'
    if kind=='ANNOUNCEMENT':
        a=conn.execute('SELECT title,category FROM announcements WHERE id=%s',(row['reference_id'],)).fetchone()
        if a:message=('Urgent: ' if a['category']=='URGENT' else '')+a['title']
    elif kind=='HOLIDAY_CHANGED':
        h=conn.execute('SELECT name,holiday_date,active FROM scheduled_holidays WHERE id=%s',(row['reference_id'],)).fetchone()
        if h:message=(f"Holiday: {h['name']} on {h['holiday_date'].strftime('%a %d %b %Y')}." if h['active'] else f"{h['name']} is no longer a holiday.")
    elif kind.startswith('LEAVE_'):
        from .leave import describe
        r=conn.execute('SELECT l.*,e.name FROM leave_requests l JOIN employees e ON e.id=l.employee_id WHERE l.id=%s',(row['reference_id'],)).fetchone()
        if r:
            word={'LEAVE_APPROVED':'approved','LEAVE_REJECTED':'rejected','LEAVE_CANCELLED':'cancelled'}.get(kind)
            message=describe(r,r['name']) if kind=='LEAVE_SUBMITTED' else f"Your leave of {describe(r)} was {word}."
    elif kind.startswith('EXPENSE_'):
        from .expenses import describe
        r=conn.execute('SELECT c.claim_date,c.category,c.amount,e.name FROM expense_claims c JOIN employees e ON e.id=c.employee_id WHERE c.id=%s',(row['reference_id'],)).fetchone()
        if r:
            word={'EXPENSE_APPROVED':'approved: it will be paid with your salary','EXPENSE_REJECTED':'rejected','EXPENSE_CANCELLED':'cancelled'}.get(kind)
            message=describe(r,r['name']) if kind=='EXPENSE_SUBMITTED' else f"Your claim of {describe(r)} was {word}."
    elif kind in ('BIRTHDAY_TODAY','BIRTHDAY_WISH'):
        p=conn.execute('SELECT name FROM employees WHERE id=%s',(row['reference_id'],)).fetchone()
        name=p['name'] if p else 'a colleague'
        message=(f"Happy birthday, {name.split()[0]}! Wishing you a wonderful year ahead from everyone at Grazetech." if kind=='BIRTHDAY_WISH'
                 else f"Today is {name}'s birthday. Send your wishes!")
    return {**row,'message':message}

@router.get('')
def inbox(before:int|None=Query(None,ge=1,le=9223372036854775807),limit:int=Query(25,ge=1,le=100),unread_only:bool=False,actor=Depends(current_employee)):
    with database() as conn:
        actor=live(conn,actor)
        if actor['role']=='EMPLOYEE':reminders(conn,actor['id'])
        ensure_birthdays(conn)
        condition,args=visible(actor)
        total=conn.execute('SELECT count(*) AS n,COALESCE(max(seq),0) AS maximum FROM notifications WHERE '+condition+' AND read_at IS NULL',args).fetchone()
        maximum=conn.execute('SELECT COALESCE(max(seq),0) AS n FROM notifications WHERE '+condition,args).fetchone()['n']
        rows=conn.execute('SELECT * FROM notifications WHERE '+condition+' AND (%s::bigint IS NULL OR seq<%s) AND (NOT %s OR read_at IS NULL) ORDER BY seq DESC LIMIT %s',(*args,before,before,unread_only,limit+1)).fetchall()
        return {'records':[public(conn,r) for r in rows[:limit]],'unread_count':total['n'],'snapshot_seq':maximum,'has_more':len(rows)>limit,'next_before':rows[limit-1]['seq'] if len(rows)>limit else None}
class ReadState(BaseModel):
    model_config=ConfigDict(extra='forbid')
    read:bool=True
class AllRead(BaseModel):
    model_config=ConfigDict(extra='forbid')
    through_seq:int=Field(ge=0,le=9223372036854775807)
@router.post('/read-all')
def all_read(body:AllRead,actor=Depends(current_employee)):
    if body.through_seq<0:raise HTTPException(422,'Invalid inbox snapshot')
    with database() as conn:
        actor=live(conn,actor);condition,args=visible(actor)
        count=conn.execute('UPDATE notifications SET read_at=clock_timestamp() WHERE '+condition+' AND seq<=%s AND read_at IS NULL',(*args,body.through_seq)).rowcount
        return {'updated':count}
@router.post('/{id}/read')
def read(id:UUID,body:ReadState,actor=Depends(current_employee)):
    with database() as conn:
        actor=live(conn,actor);condition,args=visible(actor)
        row=conn.execute('UPDATE notifications SET read_at=CASE WHEN %s THEN COALESCE(read_at,clock_timestamp()) ELSE NULL END WHERE id=%s AND '+condition+' RETURNING *',(body.read,id,*args)).fetchone()
        if not row:raise HTTPException(404,'Notification unavailable')
        return public(conn,row)

if __name__=='__main__':
    # A local scheduler may invoke this periodically; never runs migrations.
    with database() as conn:reminders(conn)
