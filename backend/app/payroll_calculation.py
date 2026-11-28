"""Pure Decimal payroll rules. Caller resolves effective dates and duplicate evidence."""
from decimal import Decimal, ROUND_HALF_UP
EIGHT_HOURS_US=28_800_000_000

def money(value):
    return Decimal(str(value)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)

def calculate_day(*,state,rate,working_us=None,payable_us=None,weekly_off=False,holiday=False,policy=None,paid_leave_us=0):
    result=dict(state=state,weekly_off=weekly_off,holiday=holiday,category='WORK',worked_hours=None,payable_hours='0.00',earnings=None,issues=[])
    if rate is None:result['issues'].append('Daily salary rate required')
    elif Decimal(str(rate))<0:raise ValueError('Negative daily rate')
    if working_us is not None:
        if working_us<0:raise ValueError('Negative working duration')
        result['worked_hours']=str(Decimal(working_us)/Decimal(3_600_000_000))
    if state=='LEAVE':
        result.update(category='LEAVE',earnings='0.00');return result
    if state=='PAID_LEAVE':
        # Approved CL/SL/EL with no attendance: paid like worked time (8 h full day, 4 h half day).
        result['category']='LEAVE';duration=paid_leave_us
    elif state in ('FULL_DAY','HALF_DAY'):duration=EIGHT_HOURS_US if state=='FULL_DAY' else EIGHT_HOURS_US//2
    elif state=='COMPLETED':
        duration=payable_us
        if duration is None:result['issues'].append('Authoritative payable duration required')
    elif state in ('OPEN','UNCLASSIFIED','FUTURE'):
        result['issues'].append('Attendance requires resolution: '+state);duration=None
    elif state=='ABSENT':duration=0
    else:raise ValueError('Unsupported attendance state')
    # Completed zero-duration work is still work: no separate off-day earnings.
    if state=='ABSENT' and (holiday or weekly_off):
        result['category']='HOLIDAY' if holiday else 'WEEKLY_OFF'
        if policy is None:
            result['issues'].append('Payroll policy configuration required.');duration=None
        elif holiday and weekly_off and not policy.get('overlap_confirmed',False):
            result['issues'].append('Manager confirmation of Holiday precedence required');duration=None
        else:
            paid=policy['holiday_paid'] if holiday else policy['weekly_off_paid'];result['paid_off']=paid;duration=EIGHT_HOURS_US if paid else 0
    if duration is not None and paid_leave_us and state!='PAID_LEAVE':duration+=paid_leave_us  # half-day leave on a worked day
    if duration is not None:
        if duration<0:raise ValueError('Negative payable duration')
        duration=min(duration,EIGHT_HOURS_US)
        if result['category'] in ('WEEKLY_OFF','HOLIDAY'):result['paid_equivalent_off_hours']=str(Decimal(duration)/Decimal(3_600_000_000))
        else:result['payable_hours']=str(Decimal(duration)/Decimal(3_600_000_000))
        if rate is not None:result['earnings']=str(money(Decimal(str(rate))*Decimal(duration)/Decimal(EIGHT_HOURS_US)))
    return result
