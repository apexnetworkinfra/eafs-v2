"""Read-only admin analytics. Explicit roster, time-zone, first-punch and due-date semantics."""
import os
from datetime import date,datetime,time,timedelta
from typing import Literal
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from fastapi import APIRouter,Depends,Query
from .db import database
from .authorization import clause,call_branch_sql
from .security import current_employee
from .tasks import live,fail

router=APIRouter(prefix='/api/v1/admin/dashboard',tags=['admin analytics'])

def policy():
    try:
        zone=os.environ.get('DASHBOARD_TIMEZONE','Asia/Kolkata');ZoneInfo(zone)
        cutoff=None # Lateness comes only from assigned-shift snapshots.
        return zone,cutoff
    except (ValueError,ZoneInfoNotFoundError):fail(503,'Dashboard timezone/lateness policy is invalid')

def window(start,end):
    zone,cutoff=policy();today=datetime.now(ZoneInfo(zone)).date()
    end=end or today;start=start or end-timedelta(days=6)
    if start>end or (end-start).days>365 or end>today:fail(422,'Choose an ordered date range of at most 366 days ending no later than today')
    return start,end,zone,cutoff

def begin(conn,actor):
    conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    conn.execute("SET LOCAL statement_timeout='8s'")
    return live(conn,actor,admin=True)

def bucket(day,granularity):
    if granularity=='week':return day-timedelta(days=day.weekday())
    if granularity=='month':return day.replace(day=1)
    return day

def preview():return os.environ.get('DASHBOARD_DATASET')=='synthetic_preview'

@router.get('/filters')
def filters(actor=Depends(current_employee)):
    zone,cutoff=policy()
    with database() as conn:
        user=begin(conn,actor)
        es,ea=clause(user,'branch_id');cs,ca=clause(user,call_branch_sql())
        rows=conn.execute(f"""SELECT DISTINCT COALESCE((SELECT name FROM branches b WHERE b.id=employees.branch_id),home_branch) AS name
          FROM employees WHERE ({es}) AND (branch_id IS NOT NULL OR home_branch IS NOT NULL)
          UNION SELECT DISTINCT c.hospital_site FROM service_calls c WHERE {cs} ORDER BY name""",(*ea,*ca)).fetchall()
        return {'branches':[r['name'] for r in rows],'timezone':zone,'late_after':None,'synthetic_preview':preview()}

@router.get('/attendance')
def attendance(start: date|None=None,end: date|None=None,granularity: Literal['day','week','month']='day',
               branch: str=Query(default='',max_length=200),q: str=Query(default='',max_length=150),
               offset: int=Query(default=0,ge=0),limit: int=Query(default=20,ge=1,le=50),actor=Depends(current_employee)):
    start,end,zone,cutoff=window(start,end);length=(end-start).days+1;previous=start-timedelta(days=length)
    params={'start':start,'end':end,'previous':previous,'zone':zone,'branch':branch,'cutoff':cutoff,'scope_branch':str(actor['branch_id']) if actor['role']=='LOCATION_ADMIN' else None}
    # Current active, attendance-eligible roster is explicit; no invented historic shift/leave roster.
    roster="""SELECT id,name,COALESCE((SELECT name FROM branches b WHERE b.id=employees.branch_id),home_branch) AS home_branch,created_at FROM employees WHERE active AND role='EMPLOYEE' AND (%(scope_branch)s::uuid IS NULL OR branch_id=%(scope_branch)s)
      AND (%(branch)s='' OR (%(branch)s='__UNASSIGNED__' AND home_branch IS NULL) OR lower(COALESCE((SELECT name FROM branches b WHERE b.id=employees.branch_id),home_branch))=lower(%(branch)s))"""
    with database() as conn:
        begin(conn,actor)
        days=conn.execute(f"""WITH roster AS ({roster}), sources AS (
          SELECT a.employee_id,COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE %(zone)s)::date) AS d,
          a.punched_in_at AS event_time,(a.shift_start_at IS NOT NULL AND a.punched_in_at>a.shift_start_at) AS is_late
          FROM attendance a JOIN roster r ON r.id=a.employee_id
          WHERE NOT EXISTS(SELECT 1 FROM effective_attendance_adjustments c WHERE c.employee_id=a.employee_id AND c.attendance_date=COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE %(zone)s)::date)) AND a.punched_in_at>=(%(previous)s::date::timestamp AT TIME ZONE %(zone)s)
          AND a.punched_in_at<((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s)
          UNION ALL SELECT m.employee_id,m.attendance_date,m.attendance_date::timestamp AT TIME ZONE %(zone)s,false FROM attendance_manual m JOIN roster r ON r.id=m.employee_id
          WHERE m.attendance_date BETWEEN %(previous)s AND %(end)s AND m.status IN ('FULL_DAY','HALF_DAY') AND NOT EXISTS(SELECT 1 FROM effective_attendance_adjustments c WHERE c.employee_id=m.employee_id AND c.attendance_date=m.attendance_date)
          UNION ALL SELECT c.employee_id,c.attendance_date,COALESCE((c.new_state->>'punched_in_at')::timestamptz,c.attendance_date::timestamp AT TIME ZONE %(zone)s),(c.new_state->>'late_status')='LATE' FROM effective_attendance_adjustments c JOIN roster r ON r.id=c.employee_id WHERE c.attendance_date BETWEEN %(previous)s AND %(end)s AND c.new_state->>'state' IN ('COMPLETED','FULL_DAY','HALF_DAY')),
          punches AS (SELECT employee_id,d,(array_agg(is_late ORDER BY event_time))[1] AS is_late FROM sources GROUP BY employee_id,d)
          SELECT g.day::date AS date,(SELECT count(*) FROM roster WHERE (created_at AT TIME ZONE %(zone)s)::date<=g.day::date) AS eligible,
          count(p.employee_id) AS present,count(p.employee_id) FILTER(WHERE p.is_late) AS late
          FROM generate_series(%(previous)s::date,%(end)s::date,interval '1 day') AS g(day) LEFT JOIN punches p ON p.d=g.day::date
          GROUP BY g.day ORDER BY g.day""",params).fetchall()
        current=[r for r in days if r['date']>=start];prior=[r for r in days if r['date']<start]
        def rate(rows):
            eligible=sum(r['eligible'] for r in rows)
            return round(100*sum(r['present'] for r in rows)/eligible,1) if eligible else None
        percent=rate(current);old=rate(prior);last=current[-1]
        duty=conn.execute(f"""WITH roster AS ({roster}) SELECT
          0 AS pending_reports, count(*) FILTER(WHERE a.punched_out_at IS NOT NULL) AS completed,
          count(*) FILTER(WHERE a.punched_in_at>=(%(start)s::date::timestamp AT TIME ZONE %(zone)s) AND d.id IS NOT NULL
           AND (length(trim(d.hospital_branch))=0 OR length(trim(d.assigned_work))=0 OR NOT(d.activity_counts ?& ARRAY['scanning','record_shifting','refilling','merging','supporting_work','quality_check','bookmark']))) AS incomplete_reports
          FROM attendance a JOIN roster r ON r.id=a.employee_id LEFT JOIN duty_reports d ON d.attendance_id=a.id
          WHERE a.punched_in_at>=(%(start)s::date::timestamp AT TIME ZONE %(zone)s)
          AND a.punched_in_at<((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s)""",params).fetchone()
        # Distinct open employees, not sessions, for cross-midnight on-duty counts.
        duty['on_duty']=conn.execute(f"""WITH roster AS ({roster}) SELECT count(DISTINCT a.employee_id) AS n FROM attendance a JOIN roster r ON r.id=a.employee_id
          WHERE a.punched_in_at<LEAST(clock_timestamp(),((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s))
          AND NOT a.administratively_closed AND (a.punched_out_at IS NULL OR a.punched_out_at>=LEAST(clock_timestamp(),((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s)))""",params).fetchone()['n']
        grouped={}
        for row in current:
            key=bucket(row['date'],granularity)
            value=grouped.setdefault(key,{'date':key,'present':0,'eligible':0,'late':0})
            for name in ('present','eligible','late'):value[name]+=row[name]
        series=[{**r,'percentage':round(r['present']*100/r['eligible'],1) if r['eligible'] else None} for r in grouped.values()]
        term='%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        params.update(term=term,offset=offset,limit=limit)
        records=conn.execute(f"""WITH roster AS ({roster}) SELECT a.id,r.name,r.home_branch,CASE WHEN c.id IS NOT NULL THEN (c.new_state->>'punched_in_at')::timestamptz ELSE a.punched_in_at END AS punched_in_at,CASE WHEN c.id IS NOT NULL THEN (c.new_state->>'punched_out_at')::timestamptz ELSE a.punched_out_at END AS punched_out_at,c.id IS NOT NULL AS administratively_corrected,
          COALESCE(d.hospital_branch,r.home_branch) AS hospital_branch,d.id AS report_id,d.assigned_work,d.remarks,
          CASE WHEN c.id IS NOT NULL THEN c.new_state->>'state' WHEN a.punched_out_at IS NULL THEN 'OPEN' ELSE 'CLOSED' END AS state,
          CASE WHEN c.id IS NOT NULL THEN (c.new_state->>'working_duration_seconds')::numeric WHEN a.punched_out_at IS NULL THEN NULL ELSE floor(extract(epoch FROM a.punched_out_at-a.punched_in_at))::bigint END AS working_duration_seconds,
          CASE WHEN d.id IS NULL THEN 'NOT_APPLICABLE'
          WHEN length(trim(d.hospital_branch))=0 OR length(trim(d.assigned_work))=0 OR NOT(d.activity_counts ?& ARRAY['scanning','record_shifting','refilling','merging','supporting_work','quality_check','bookmark']) THEN 'INCOMPLETE_LEGACY_REPORT'
          ELSE 'SUBMITTED' END AS report_status,count(*) OVER() AS total_records
          FROM attendance a JOIN roster r ON r.id=a.employee_id LEFT JOIN duty_reports d ON d.attendance_id=a.id LEFT JOIN effective_attendance_adjustments c ON c.employee_id=a.employee_id AND c.attendance_date=COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE %(zone)s)::date)
          WHERE a.punched_in_at>=(%(start)s::date::timestamp AT TIME ZONE %(zone)s)
          AND a.punched_in_at<((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s) AND r.name ILIKE %(term)s
          ORDER BY a.punched_in_at DESC,a.id LIMIT %(limit)s OFFSET %(offset)s""",params).fetchall()
        from .attendance_management import daily_data,summary
        allowed_ids={r['id'] for r in conn.execute(roster,params)}
        day_rows=[r for r in daily_data(conn,actor,end) if r['employee_id'] in allowed_ids]
        accurate=summary(day_rows)
        return {'start':start,'end':end,'as_of':end,'timezone':zone,'late_after':None,'synthetic_preview':preview(),
          'kpis':{'total_employees':last['eligible'],'present':last['present'],'absent':accurate['absent'],'unclassified':accurate['unclassified'],'manual_full_day':accurate['manual_full_day'],'manual_half_day':accurate['manual_half_day'],'leave':accurate['leave'],
                  'late':last['late'],**duty,'attendance_percentage':percent,'trend_points':round(percent-old,1) if percent is not None and old is not None else None},
          'series':series,'records':records,'has_more':bool(records and offset+len(records)<records[0]['total_records']),
          'definitions':'Current active employee roster; absent only with an assigned, elapsed shift; unconfigured days remain unclassified. Lateness uses assigned shift snapshots. KPI date is range end; rate is employee-days. Branch is current assigned branch.'}

@router.get('/tasks')
def tasks(start: date|None=None,end: date|None=None,branch: str=Query(default='',max_length=200),actor=Depends(current_employee)):
    start,end,zone,_=window(start,end)
    p={'start':start,'end':end,'zone':zone,'branch':branch,'actor':actor['id'],'scope_branch':str(actor['branch_id']) if actor['role']=='LOCATION_ADMIN' else None}
    cohort=f"""SELECT c.*,CASE WHEN c.status='OPEN' AND EXISTS(SELECT 1 FROM assignments a WHERE a.call_id=c.id AND a.ended_at IS NULL AND a.accepted_at IS NOT NULL)
      THEN 'IN_PROGRESS' ELSE c.status END AS display_status FROM service_calls c
      WHERE (%(scope_branch)s::uuid IS NULL OR {call_branch_sql()}=%(scope_branch)s) AND c.assignment_date BETWEEN %(start)s AND %(end)s AND (%(branch)s='' OR lower(c.hospital_site)=lower(%(branch)s))"""
    with database() as conn:
        begin(conn,actor)
        kpis=conn.execute(f"""WITH calls AS ({cohort}) SELECT count(*) AS total,
          count(*) FILTER(WHERE display_status='OPEN') AS open,count(*) FILTER(WHERE display_status='IN_PROGRESS') AS in_progress,
          count(*) FILTER(WHERE status='ON_HOLD') AS on_hold,count(*) FILTER(WHERE status='CLOSED') AS completed,
          count(*) FILTER(WHERE status='REWORK') AS rework,count(*) FILTER(WHERE status='PENDING_APPROVAL') AS pending_approval,
          count(*) FILTER(WHERE status='PENDING_APPROVAL' AND original_assigner_id=%(actor)s) AS my_pending_approvals,
          count(*) FILTER(WHERE status<>'CLOSED' AND due_date<%(end)s) AS overdue,
          count(*) FILTER(WHERE status<>'CLOSED' AND due_date IS NULL) AS no_due_date FROM calls""",p).fetchone()
        workload=conn.execute(f"""WITH calls AS ({cohort}) SELECT e.id,e.name,count(*) AS assigned,
          count(*) FILTER(WHERE a.accepted_at IS NOT NULL) AS accepted FROM assignments a JOIN calls c ON c.id=a.call_id
          JOIN employees e ON e.id=a.engineer_id WHERE a.ended_at IS NULL AND c.status<>'CLOSED'
          GROUP BY e.id,e.name ORDER BY assigned DESC,e.name,e.id LIMIT 20""",p).fetchall()
        hospitals=conn.execute(f"""WITH calls AS ({cohort}) SELECT hospital_site,count(*) AS total,
          count(*) FILTER(WHERE status='CLOSED') AS completed FROM calls GROUP BY hospital_site ORDER BY total DESC,hospital_site LIMIT 20""",p).fetchall()
        trend=conn.execute(f"""SELECT date_trunc('week',v.reviewed_at AT TIME ZONE %(zone)s)::date AS date,count(*) AS completed
          FROM report_reviews v JOIN service_reports r ON r.id=v.report_id JOIN service_calls c ON c.id=r.call_id
          WHERE v.decision='APPROVED' AND v.reviewed_at>=(%(start)s::date::timestamp AT TIME ZONE %(zone)s)
          AND v.reviewed_at<((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s)
          AND (%(scope_branch)s::uuid IS NULL OR {call_branch_sql()}=%(scope_branch)s) AND (%(branch)s='' OR lower(c.hospital_site)=lower(%(branch)s)) GROUP BY 1 ORDER BY 1""",p).fetchall()
        approvals=conn.execute(f"""WITH calls AS ({cohort}) SELECT id,call_number,hospital_site,priority FROM calls
          WHERE status='PENDING_APPROVAL' AND original_assigner_id=%(actor)s ORDER BY created_at,id LIMIT 10""",p).fetchall()
        recent=conn.execute(f"""SELECT t.id,t.kind,t.created_at,c.call_number,c.priority,c.hospital_site FROM task_events t
          JOIN service_calls c ON c.id=t.call_id WHERE t.created_at>=(%(start)s::date::timestamp AT TIME ZONE %(zone)s)
          AND t.created_at<((%(end)s::date+1)::timestamp AT TIME ZONE %(zone)s)
          AND (%(scope_branch)s::uuid IS NULL OR {call_branch_sql()}=%(scope_branch)s) AND (%(branch)s='' OR lower(c.hospital_site)=lower(%(branch)s)) ORDER BY t.created_at DESC,t.id DESC LIMIT 12""",p).fetchall()
        values={r['date']:r['completed'] for r in trend};weeks=[];d=bucket(start,'week')
        while d<=end:
            weeks.append({'date':d,'completed':values.get(d,0)});d+=timedelta(days=7)
        return {'start':start,'end':end,'timezone':zone,'synthetic_preview':preview(),'kpis':kpis,'workload':workload,'hospitals':hospitals,
                'completion_trend':weeks,'approvals':approvals,'recent':recent,
                'definitions':'Cards use calls assigned in the date window and their current status. In progress means an active engineer accepted. Overdue requires an explicit due date. Completion trend/activity use actual event dates.'}
