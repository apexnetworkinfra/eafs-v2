"""Shared effective scheduling rules. No default shift; Sunday off is the explicit Module 5 policy."""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from fastapi import HTTPException

def local_instant(day,value,zone,fold=None):
    naive=datetime.combine(day,value);tz=ZoneInfo(zone)
    candidates=[naive.replace(tzinfo=tz,fold=f) for f in (0,1)]
    valid=[c for c in candidates if c.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)==naive]
    if not valid:raise HTTPException(422,'Shift time does not exist during the daylight-saving transition')
    if len({c.utcoffset() for c in valid})>1 and fold is None:raise HTTPException(422,'Ambiguous daylight-saving time: explicitly select first or second occurrence')
    return candidates[fold or 0].astimezone(timezone.utc)

class ScheduleContext:
    def __init__(self,conn,start,end):
        self.policies=conn.execute('SELECT * FROM weekly_off_policies WHERE active AND effective_from<=%s AND (effective_until IS NULL OR effective_until>=%s)',(end,start)).fetchall()
        self.holidays=conn.execute('SELECT * FROM scheduled_holidays WHERE active AND holiday_date BETWEEN %s AND %s',(start,end)).fetchall()
        self.days=conn.execute('SELECT * FROM attendance_day_rules WHERE attendance_date BETWEEN %s AND %s',(start,end)).fetchall()
    def off(self,employee,branch,day):
        holidays=[r['name'] for r in self.holidays if r['holiday_date']==day and r['branch_id'] in (None,branch)]
        legacy=next((r for r in self.days if r['branch_id']==branch and r['attendance_date']==day),None)
        if holidays:return {'kind':'HOLIDAY','label':' / '.join(holidays),'source':'SCHEDULED_HOLIDAY'}
        if legacy:return {'kind':legacy['kind'],'label':legacy['label'],'source':'EXISTING_DAY_RULE'}
        policies=[r for r in self.policies if r['effective_from']<=day and (not r['effective_until'] or r['effective_until']>=day) and (r['employee_id']==employee or r['employee_id'] is None and r['branch_id'] in (None,branch))]
        policies.sort(key=lambda r:(r['employee_id'] is not None,r['branch_id'] is not None,r['effective_from'],str(r['id'])),reverse=True)
        weekdays=policies[0]['weekdays'] if policies else [6]
        return {'kind':'WEEKLY_OFF','label':'Weekly Off','source':'CONFIGURED_POLICY' if policies else 'DEFAULT_SUNDAY'} if day.weekday() in weekdays else None
