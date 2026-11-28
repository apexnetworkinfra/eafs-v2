"""Build deterministic snapshots from Module 6 attendance authority."""
import calendar,json,hashlib
from datetime import date,timedelta
from decimal import Decimal
from fastapi import HTTPException
from .correction_policy import organization_today,branch_on
from .scheduling_rules import ScheduleContext
from .payroll_calculation import calculate_day,money

def encode(value):return json.loads(json.dumps(value,default=str))
def digest(value):return hashlib.sha256(json.dumps(encode(value),sort_keys=True,separators=(',',':')).encode()).hexdigest()
def month_end(period):return period.replace(day=calendar.monthrange(period.year,period.month)[1])

def calculate(conn,employee,period):
    from .joining import decrypt
    end=month_end(period);today=organization_today(conn);now=conn.execute('SELECT clock_timestamp() AS t').fetchone()['t']
    emp=conn.execute('SELECT e.id,e.name,e.employee_code,e.branch_id,e.active,b.name AS branch_name FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE e.id=%s',(employee,)).fetchone()
    if not emp:raise HTTPException(404,'Employee unavailable')
    profile=conn.execute("SELECT id,encrypted_profile FROM joining_records WHERE employee_id=%s AND status='COMPLETE'",(employee,)).fetchone()
    issues=[];joining=None
    if profile:
        value=json.loads(decrypt(profile['encrypted_profile'],profile['id'])).get('joining_date')
        if value:joining=date.fromisoformat(value)
    if joining is None:issues.append('Verified joining date required')
    rates=conn.execute('SELECT * FROM payroll_rates WHERE employee_id=%s AND effective_from<=%s ORDER BY effective_from DESC,seq DESC',(employee,end)).fetchall()
    policies=conn.execute('SELECT * FROM payroll_policies WHERE effective_from<=%s ORDER BY effective_from DESC,seq DESC',(end,)).fetchall()
    attendance=conn.execute('SELECT * FROM payroll_authoritative_attendance WHERE employee_id=%s AND attendance_date BETWEEN %s AND %s',(employee,period,end)).fetchall()
    shifts=conn.execute('SELECT * FROM attendance_shift_assignments WHERE employee_id=%s AND attendance_date BETWEEN %s AND %s AND active',(employee,period,end)).fetchall()
    late=conn.execute('SELECT attendance_date,bool_or(punched_in_at>shift_start_at) AS late FROM attendance WHERE employee_id=%s AND attendance_date BETWEEN %s AND %s GROUP BY attendance_date',(employee,period,end)).fetchall()
    corrections=conn.execute('SELECT attendance_date,new_state FROM effective_attendance_adjustments WHERE employee_id=%s AND attendance_date BETWEEN %s AND %s',(employee,period,end)).fetchall()
    from .leave import approved_between
    leaves=approved_between(conn,employee,period,end)
    context=ScheduleContext(conn,period,end);branch_names={str(r['id']):r['name'] for r in conn.execute('SELECT id,name FROM branches')};days=[];day=period
    while day<=end:
        if joining and day<joining:day+=timedelta(days=1);continue
        entries=[r for r in attendance if r['attendance_date']==day]
        if len(entries)>1:issues.append(str(day)+': Ambiguous attendance evidence; reconciliation required')
        record=entries[0] if len(entries)==1 else None
        try:branch=branch_on(conn,employee,day)
        except HTTPException as ex:branch=None;issues.append(str(day)+': '+str(ex.detail))
        holiday=any(h['holiday_date']==day and h['branch_id'] in (None,branch) for h in context.holidays) or any(h['attendance_date']==day and h['branch_id']==branch and h['kind']=='HOLIDAY' for h in context.days)
        weekly=[r for r in context.policies if r['effective_from']<=day and (not r['effective_until'] or r['effective_until']>=day) and (r['employee_id']==employee or r['employee_id'] is None and r['branch_id'] in (None,branch))]
        weekly.sort(key=lambda r:(r['employee_id'] is not None,r['branch_id'] is not None,r['effective_from'],str(r['id'])),reverse=True)
        off=day.weekday() in (weekly[0]['weekdays'] if weekly else [6]) or any(h['attendance_date']==day and h['branch_id']==branch and h['kind']=='WEEKLY_OFF' for h in context.days)
        assigned=any(s['attendance_date']==day and s['ends_at']<=now for s in shifts)
        state=record['state'] if record else ('FUTURE' if day>today else 'ABSENT' if off or holiday or assigned else 'UNCLASSIFIED')
        # Approved leave on a working day (not Sunday/holiday) with no attendance: CL/SL/EL are paid
        # (8 h, or 4 h for a half day); LOP is unpaid leave. When the day has punches, the punches
        # decide status and pay, and the leave adds nothing (owner decision, Step 6 question 7).
        leave=next((l for l in leaves if l['start_date']<=day<=l['end_date']),None) if not (off or holiday) else None
        leave_us=0
        if leave and (not record or record['state']=='LEAVE'):
            if leave['kind']=='LOP':state='LEAVE'
            else:leave_us=14400000000 if leave['half']!='NONE' else 28800000000;state='PAID_LEAVE'
        rate=next((r for r in rates if r['effective_from']<=day),None);policy=next((r for r in policies if r['effective_from']<=day),None)
        policy_value=({'weekly_off_paid':policy['weekly_off_paid'],'holiday_paid':policy['holiday_paid'],'overlap_confirmed':policy['overlap_confirmed']} if policy else None)
        value=calculate_day(state=state,rate=rate['daily_rate'] if rate else None,working_us=record['working_duration_microseconds'] if record else None,payable_us=record['payable_duration_microseconds'] if record else None,weekly_off=off,holiday=holiday,policy=policy_value,paid_leave_us=leave_us)
        correction=next((r for r in corrections if r['attendance_date']==day),None)
        is_late=correction['new_state'].get('late_status')=='LATE' if correction else any(r['attendance_date']==day and r['late'] for r in late)
        if leave:  # only when present: snapshots of months without leave keep their hash
            lop=leave['kind']=='LOP' and state=='LEAVE'
            value.update(leave_kind=leave['kind'],paid_leave_days=str(Decimal(leave_us)/Decimal(28800000000)),lop_days=str(Decimal('0.5') if lop and leave['half']!='NONE' else Decimal(1) if lop else Decimal(0)))
        value.update(date=str(day),branch_name=branch_names.get(str(branch),'Not configured'),branch_id=str(branch) if branch else None,rate=str(rate['daily_rate']) if rate else None,rate_id=str(rate['id']) if rate else None,policy=encode(policy) if policy else None,late=is_late,evidence=encode(record))
        issues.extend(str(day)+': '+e for e in value['issues']);days.append(value);day+=timedelta(days=1)
    summary={key:sum(d['state']==state for d in days) for key,state in [('full_days','FULL_DAY'),('half_days','HALF_DAY'),('leave_days','LEAVE')]}
    if leaves:
        summary['paid_leave_days']=str(sum((Decimal(d.get('paid_leave_days','0')) for d in days),Decimal(0)))
        summary['lop_days']=str(sum((Decimal(d.get('lop_days','0')) for d in days),Decimal(0)))
    summary.update(late_days=sum(d['late'] for d in days),worked_hours=str(sum((Decimal(d['worked_hours'] or '0') for d in days),Decimal(0))),payable_hours=str(sum((Decimal(d['payable_hours']) for d in days),Decimal(0))))
    for category in ('WEEKLY_OFF','HOLIDAY'):
        key=category.lower();summary[key+'_days']=sum(d[key] for d in days)
        summary['paid_'+key+'_days']=sum(d['category']==category and d.get('paid_off') is True for d in days)
        summary['unpaid_'+key+'_days']=sum(d['category']==category and d.get('paid_off') is False for d in days)
        summary[key+'_earnings']=str(money(sum((Decimal(d['earnings'] or '0') for d in days if d['category']==category),Decimal(0))))
    result={'employee':emp,'period':period,'joining_date':joining,'days':days,'summary':summary,'earnings':money(sum((Decimal(d['earnings'] or '0') for d in days),Decimal(0))),'issues':sorted(set(issues)),'overlap_rule':'HOLIDAY_PRECEDENCE'}
    # Approved expense claims are paid back with this month's salary, as a separate line.
    # Only added when there are claims, so snapshots of months without claims keep their hash.
    from .expenses import approved_for
    claims=approved_for(conn,employee,period,end)
    if claims:
        result['reimbursements']=[{'id':c['id'],'date':c['claim_date'],'category':c['category'],'amount':c['amount']} for c in claims]
        result['reimbursement_total']=money(sum((c['amount'] for c in claims),Decimal(0)))
    return encode(result)
