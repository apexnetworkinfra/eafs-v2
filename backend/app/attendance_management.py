"""Read-only calendars/reports plus audited manual attendance. Real punches remain in attendance.py."""
import calendar,io,math,os
from datetime import date,timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Query,Response
from pydantic import BaseModel,ConfigDict,Field
from psycopg.errors import UniqueViolation
from .db import database
from .security import current_employee,admin,audit
from .identity import lock_identity,require_live_admin
from .authorization import require_branch
from .attendance_policy import server_clock,timezone_for,enrich
from .scheduling_rules import ScheduleContext
from .correction_policy import overlay,latest,no_adjustment
router=APIRouter(prefix='/api/v1/attendance-management',tags=['attendance management'])

def check_scope(actor,branch):
    if actor['role']=='LOCATION_ADMIN':
        if branch and branch!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        return actor['branch_id']
    return branch

DEFAULT_RADIUS=150  # branches always store their own radius; this only covers rows without one
FULL_DAY_SECONDS=8*3600   # locked rule: 8 h worked = full day (no fixed office hours)
HALF_DAY_SECONDS=int(4.5*3600)

def distance_m(lat1,lon1,lat2,lon2):
    """Great-circle distance in metres (haversine)."""
    r=6371000.0;p1,p2=math.radians(float(lat1)),math.radians(float(lat2))
    dp=p2-p1;dl=math.radians(float(lon2)-float(lon1))
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return int(round(2*r*math.asin(math.sqrt(a))))

def day_status(row,day,today,now):
    """One status per employee per day for the hours-based rule:
    leave > off day > incomplete/working > hours (>=8 h Present, >=4.5 h Half day, else Short) > Absent."""
    state=row.get('state');off=row.get('day_off');source=row.get('source')
    if source=='MANUAL':
        return {'FULL_DAY':'PRESENT','HALF_DAY':'HALF_DAY','LEAVE':'ON_LEAVE'}.get(row.get('manual_status'),'PRESENT')
    if source=='LEAVE':return 'ON_LEAVE'
    if source=='PUNCH':
        if off:return 'OFF_DAY_WORK'
        if state=='OPEN':return 'WORKING' if day>=today else 'INCOMPLETE'
        secs=row.get('working_duration_seconds') or 0
        return 'PRESENT' if secs>=FULL_DAY_SECONDS else 'HALF_DAY' if secs>=HALF_DAY_SECONDS else 'SHORT_DAY'
    if off:return 'HOLIDAY' if off.get('kind')=='HOLIDAY' else 'OFF'
    return 'NOT_PUNCHED_IN' if day>=today else 'ABSENT'

def add_live_fields(row,geo,day,today,now,rules=None):
    b=geo.get(row.get('branch_id')) or {}
    rule=(rules or {}).get(row.get('employee_id'),'OFFICE');row['location_rule']=rule
    row['distance_m']=None;row['out_of_range']=None;row['geofence_m']=b.get('geofence_m')
    if row.get('in_lat') is not None and b.get('latitude') is not None:
        row['distance_m']=distance_m(row['in_lat'],row['in_lon'],b['latitude'],b['longitude'])
        # Only Office staff are checked against the office radius; Field and Off are never "out of range".
        row['out_of_range']=rule=='OFFICE' and row['distance_m']>(b.get('geofence_m') or DEFAULT_RADIUS)
    if row.get('state')=='OPEN' and row.get('punched_in_at') is not None and day>=today:
        row['worked_seconds']=max(0,int((now-row['punched_in_at']).total_seconds()))
    else:row['worked_seconds']=int(row['working_duration_seconds']) if row.get('working_duration_seconds') is not None else None
    row['day_status']=day_status(row,day,today,now)
    return row

def daily_data(conn,actor,day,branch=None,q='',employee_id=None,include_inactive=False):
    if actor['role']=='EMPLOYEE':employee_id=actor['id']
    branch=check_scope(actor,branch)
    params={'day':day,'branch':branch,'employee':employee_id,'q':q.strip(),'inactive':include_inactive}
    common="e.role='EMPLOYEE' AND (%(inactive)s OR e.active) AND (%(employee)s::uuid IS NULL OR e.id=%(employee)s) AND (strpos(lower(e.name),lower(%(q)s))>0 OR strpos(lower(COALESCE(e.employee_code,'')),lower(%(q)s))>0)"
    people=conn.execute(f"SELECT e.id,e.name AS employee_name,e.employee_code,e.branch_id,b.name AS branch_name,e.active FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE {common} AND (%(branch)s::uuid IS NULL OR e.branch_id=%(branch)s)",params).fetchall()
    real=conn.execute(f"""SELECT a.*,e.name AS employee_name,e.employee_code,e.active,b.name AS branch_name FROM attendance a JOIN employees e ON e.id=a.employee_id LEFT JOIN branches b ON b.id=a.branch_id
       WHERE {common} AND COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=%(day)s AND (%(branch)s::uuid IS NULL OR a.branch_id=%(branch)s) ORDER BY a.punched_in_at,a.id""",params).fetchall()
    manual=conn.execute(f"""SELECT m.*,e.name AS employee_name,e.employee_code,e.active,b.name AS branch_name FROM attendance_manual m JOIN employees e ON e.id=m.employee_id JOIN branches b ON b.id=m.branch_id
       WHERE {common} AND m.attendance_date=%(day)s AND (%(branch)s::uuid IS NULL OR m.branch_id=%(branch)s)""",params).fetchall()
    roster={p['id']:p for p in people};sessions={};manuals={p['employee_id']:p for p in manual}
    for p in real:sessions.setdefault(p['employee_id'],[]).append(p)
    for p in real+manual:roster[p['employee_id']]={'id':p['employee_id'],**{k:p[k] for k in ('employee_name','employee_code','branch_id','branch_name','active')}}
    shifts={p['employee_id']:p for p in conn.execute('SELECT * FROM attendance_shift_assignments WHERE active AND attendance_date=%s',(day,))}
    scheduling=ScheduleContext(conn,day,day)
    stamp=server_clock(conn);rows=[];zones={}
    geo={r['id']:r for r in conn.execute('SELECT id,latitude,longitude,geofence_m FROM branches')}
    rules={r['id']:r['location_rule'] for r in conn.execute('SELECT id,location_rule FROM employees')}
    from .leave import approved_on
    leaves=approved_on(conn,day,list(roster)) if roster else {}
    for id,p in roster.items():
        if p['branch_id'] not in zones:zones[p['branch_id']]=timezone_for(conn,p['branch_id'])
        off=scheduling.off(id,p['branch_id'],day)
        zone=zones[p['branch_id']];today=stamp.astimezone(ZoneInfo(zone)).date();shift=shifts.get(id)
        if shift and shift['branch_id'] not in (None,p['branch_id']):shift=None
        row={**p,'employee_id':id,'date':day,'timezone':zone,'source':'NONE','attendance_id':None,'manual_id':None,'punched_in_at':None,'punched_out_at':None,'in_lat':None,'in_lon':None,'out_lat':None,'out_lon':None,'working_duration_microseconds':None,'payable_duration_microseconds':None,'working_duration_seconds':None,'payable_duration_seconds':None,'manual_status':None,'late_status':'SHIFT_NOT_ASSIGNED' if not shift else 'NOT_APPLICABLE','shift_start_at':shift['starts_at'] if shift else None,'shift_end_at':shift['ends_at'] if shift else None,'shift_label':shift['label'] if shift else None}
        if id in sessions:
            items=sessions[id];last=enrich(items[-1]);total=None if any(x['punched_out_at'] is None for x in items) else sum(enrich(x)['working_duration_microseconds'] for x in items)
            row.update({k:last.get(k) for k in ('punched_in_at','punched_out_at','in_lat','in_lon','out_lat','out_lon','shift_start_at','shift_end_at','shift_label','late_status')})
            row.update(timezone=last.get('attendance_timezone') or 'Asia/Kolkata',source='PUNCH',attendance_id=last['id'],session_ids=[x['id'] for x in items],state='OPEN' if total is None else 'COMPLETED',working_duration_microseconds=total,payable_duration_microseconds=min(total,28800000000) if total is not None else None,working_duration_seconds=total/1000000 if total is not None else None,payable_duration_seconds=min(total,28800000000)/1000000 if total is not None else None)
            if any(enrich(x)['late_status']=='LATE' for x in items):row['late_status']='LATE'
        elif id in manuals:
            m=manuals[id];row.update(timezone=m['timezone'],source='MANUAL',manual_id=m['id'],state=m['status'],manual_status=m['status'],payable_duration_microseconds=m['payable_duration_microseconds'],payable_duration_seconds=m['payable_duration_microseconds']/1000000,manual_reason=m['reason'],entered_by=m['created_by'],updated_by=m['updated_by'],updated_at=m['updated_at'])
        elif off:row.update(state=off['kind'],day_label=off['label'])
        elif shift and ((shift['ends_at'] is not None and stamp>=shift['ends_at']) or (shift['ends_at'] is None and day<today)):row['state']='ABSENT'
        else:row['state']='NO_ATTENDANCE'
        overlay(row,latest(conn,id,day))
        # Approved leave is a read-time overlay: only on working days with no punch, manual entry or correction.
        lv=leaves.get(id);row['leave']=None
        if lv and not off:
            row['leave']={'request_id':lv['id'],'kind':lv['kind'],'half':lv['half']}
            if row['source']=='NONE':row.update(source='LEAVE',state='LEAVE',late_status='NOT_APPLICABLE')
        row['day_off']=off
        rows.append(add_live_fields(row,geo,day,today,stamp,rules))
    ids=[r['attendance_id'] for r in rows if r.get('attendance_id')]
    places={}
    if ids:
        for p in conn.execute('SELECT attendance_id,kind,place FROM attendance_places WHERE attendance_id = ANY(%s)',(ids,)):
            places[(p['attendance_id'],p['kind'])]=p['place']
    offline={}
    if ids:
        for o in conn.execute("SELECT attendance_id,bool_or(received_at-captured_at>interval '24 hours') AS review FROM attendance_offline WHERE attendance_id = ANY(%s) GROUP BY attendance_id",(ids,)):
            offline[o['attendance_id']]=o['review']
    from .face import checks_for
    faces=checks_for(conn,ids)
    for r in rows:
        r['face']=faces.get(r.get('attendance_id'))
        r['in_place']=places.get((r.get('attendance_id'),'IN'));r['out_place']=places.get((r.get('attendance_id'),'OUT'))
        r['offline']=r.get('attendance_id') in offline;r['offline_review']=bool(offline.get(r.get('attendance_id')))
    return sorted(rows,key=lambda x:(x['employee_name'].lower(),str(x['employee_id'])))

def summary(rows):
    active=[r for r in rows if r['active']]
    counts={s:sum(r['state']==s for r in active) for s in ('FULL_DAY','HALF_DAY','LEAVE','ABSENT','NO_ATTENDANCE')}
    live={k:sum(r.get('day_status')==k for r in active) for k in ('PRESENT','WORKING','HALF_DAY','SHORT_DAY','ABSENT','ON_LEAVE','OFF','HOLIDAY','OFF_DAY_WORK','INCOMPLETE','NOT_PUNCHED_IN')}
    live['OUT_OF_RANGE']=sum(bool(r.get('out_of_range')) for r in active)
    return {'live':live,'total_employees':len(active),'present':sum(r['state'] in ('OPEN','COMPLETED','FULL_DAY','HALF_DAY') for r in active),'late':sum(r['late_status']=='LATE' for r in active),'absent':counts['ABSENT'],'manual_full_day':counts['FULL_DAY'],'manual_half_day':counts['HALF_DAY'],'leave':counts['LEAVE'],'unclassified':counts['NO_ATTENDANCE']}

@router.get('/daily')
def daily(day:date|None=None,branch_id:UUID|None=None,employee_id:UUID|None=None,q:str=Query('',max_length=150),include_inactive:bool=False,status:str=Query('',max_length=30),offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),actor=Depends(admin)):
    with database() as conn:
        require_live_admin(conn,actor);branch_id=check_scope(actor,branch_id)
        day=day or server_clock(conn).astimezone(ZoneInfo(timezone_for(conn,branch_id))).date()
        rows=daily_data(conn,actor,day,branch_id,q,employee_id,include_inactive);by={}
        for r in rows:by.setdefault(str(r['branch_id']),[]).append(r)
        shown=[r for r in rows if not status or (r.get('out_of_range') if status=='OUT_OF_RANGE' else r.get('day_status')==status)]
        return {'date':day,'summary':summary(rows),'branches':[{'branch_id':key,'branch_name':value[0]['branch_name'],'summary':summary(value)} for key,value in by.items()],'records':shown[offset:offset+limit],'has_more':offset+limit<len(shown),'total':len(shown),'definitions':'Current active roster; absence only with an assigned shift whose day has ended. Missing schedules remain unclassified.'}

@router.get('/calendar')
def monthly(year:int=Query(ge=2000,le=2100),month:int=Query(ge=1,le=12),employee_id:UUID|None=None,actor=Depends(current_employee)):
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id']:raise HTTPException(403,'Own attendance only')
        employee_id=actor['id']
    if not employee_id:raise HTTPException(422,'Select an employee')
    with database() as conn:
        person=conn.execute("SELECT id,branch_id FROM employees WHERE id=%s AND role='EMPLOYEE'",(employee_id,)).fetchone()
        if not person:raise HTTPException(404,'Employee unavailable')
        if actor['role']=='LOCATION_ADMIN' and person['branch_id']!=actor['branch_id'] and not conn.execute('SELECT 1 FROM attendance WHERE employee_id=%s AND branch_id=%s',(employee_id,actor['branch_id'])).fetchone():raise HTTPException(404,'Employee unavailable')
        days=[]
        for n in range(1,calendar.monthrange(year,month)[1]+1):
            day=date(year,month,n);rows=daily_data(conn,actor,day,employee_id=employee_id,include_inactive=True);days.append(rows[0] if rows else {'date':day,'state':'UNAVAILABLE'})
        return {'year':year,'month':month,'days':days,'summary':{'days_in_month':len(days),'present_days':sum(d['state'] in ('OPEN','COMPLETED','FULL_DAY','HALF_DAY') for d in days),'late_days':sum(d.get('late_status')=='LATE' for d in days),'payable_duration_microseconds':sum(d.get('payable_duration_microseconds') or 0 for d in days)}}

class Manual(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    employee_id:UUID
    attendance_date:date
    status:Literal['FULL_DAY','HALF_DAY','LEAVE']
    reason:str=Field(default='',max_length=2000)

@router.post('/manual',status_code=201)
def manual_create(body:Manual,actor=Depends(admin)):
    try:
        with database() as conn:
            lock_identity(conn);require_live_admin(conn,actor)
            person=conn.execute("SELECT id,branch_id,active FROM employees WHERE id=%s AND role='EMPLOYEE' FOR UPDATE",(body.employee_id,)).fetchone()
            if not person or actor['role']=='LOCATION_ADMIN' and person['branch_id']!=actor['branch_id']:raise HTTPException(404,'Employee unavailable')
            if not person['active']:raise HTTPException(409,'Inactive employees cannot receive new manual attendance')
            no_adjustment(conn,body.employee_id,body.attendance_date)
            require_branch(conn,person['branch_id']);zone=timezone_for(conn,person['branch_id'])
            if body.attendance_date>server_clock(conn).astimezone(ZoneInfo(zone)).date():raise HTTPException(422,'Future manual attendance is not allowed')
            if conn.execute('SELECT 1 FROM attendance_manual WHERE employee_id=%s AND attendance_date=%s',(body.employee_id,body.attendance_date)).fetchone():raise HTTPException(409,'Manual attendance exists. Open it and explicitly confirm a correction instead.')
            row=conn.execute('INSERT INTO attendance_manual(employee_id,branch_id,attendance_date,timezone,status,reason,created_by,updated_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(body.employee_id,person['branch_id'],body.attendance_date,zone,body.status,body.reason,actor['id'],actor['id'])).fetchone();audit(conn,actor['id'],'MANUAL_ATTENDANCE_CREATED',row['id']);return row
    except UniqueViolation:raise HTTPException(409,'Attendance conflict: existing real or manual records were preserved')

class ManualCorrection(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    status:Literal['FULL_DAY','HALF_DAY','LEAVE']
    reason:str=Field(min_length=1,max_length=2000)
    expected_updated_at:str
    confirm:Literal[True]

@router.put('/manual/{id}')
def manual_update(id:UUID,body:ManualCorrection,actor=Depends(admin)):
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor)
        row=conn.execute('SELECT * FROM attendance_manual WHERE id=%s FOR UPDATE',(id,)).fetchone()
        if not row or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Manual attendance unavailable')
        no_adjustment(conn,row['employee_id'],row['attendance_date'])
        from datetime import datetime
        try:expected=datetime.fromisoformat(body.expected_updated_at.replace('Z','+00:00'))
        except ValueError:raise HTTPException(422,'Reload the latest manual record')
        if expected!=row['updated_at']:raise HTTPException(409,'Record changed. Reload before correcting.')
        row=conn.execute('UPDATE attendance_manual SET status=%s,reason=%s,updated_by=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(body.status,body.reason,actor['id'],id)).fetchone();audit(conn,actor['id'],'MANUAL_ATTENDANCE_UPDATED',id);return row

@router.get('/manual/{id}/history')
def manual_history(id:UUID,actor=Depends(current_employee)):
    with database() as conn:
        row=conn.execute('SELECT * FROM attendance_manual WHERE id=%s',(id,)).fetchone()
        if not row or actor['role']=='EMPLOYEE' and row['employee_id']!=actor['id'] or actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(404,'Manual attendance unavailable')
        return conn.execute('SELECT * FROM attendance_manual_history WHERE manual_id=%s ORDER BY changed_at,id',(id,)).fetchall()

def format_duration(us):
    if us is None:return 'Not recorded'
    seconds,rem=divmod(us,1000000);hours,remainder=divmod(seconds,3600);minutes,seconds=divmod(remainder,60)
    return f'{hours:02}:{minutes:02}:{seconds:02}.{rem:06}'

@router.get('/export')
def export(start:date,end:date,format:Literal['pdf','xlsx'],branch_id:UUID|None=None,employee_id:UUID|None=None,status:str=Query('',max_length=30),detailed:bool=False,actor=Depends(admin)):
    if end<start or (end-start).days>92:raise HTTPException(422,'Choose a range of at most 93 days')
    allowed=('', 'OPEN','COMPLETED','LATE','FULL_DAY','HALF_DAY','LEAVE','ABSENT','NO_ATTENDANCE','WEEKLY_OFF','HOLIDAY')
    if status not in allowed:raise HTTPException(422,'Invalid attendance status')
    with database() as conn:
        require_live_admin(conn,actor);branch_id=check_scope(actor,branch_id);rows=[]
        if actor['role']=='LOCATION_ADMIN' and employee_id:
            p=conn.execute('SELECT branch_id FROM employees WHERE id=%s',(employee_id,)).fetchone()
            if not p or p['branch_id']!=actor['branch_id'] and not conn.execute('SELECT 1 FROM attendance WHERE employee_id=%s AND branch_id=%s',(employee_id,actor['branch_id'])).fetchone():raise HTTPException(404,'Employee unavailable')
        day=start
        while day<=end:
            rows.extend(r for r in daily_data(conn,actor,day,branch_id,employee_id=employee_id,include_inactive=True) if (not status or r['late_status']=='LATE' if status=='LATE' else not status or r['state']==status))
            if len(rows)>10000:raise HTTPException(422,'Export too large. Reduce date range or select an employee/branch.')
            day+=timedelta(days=1)
        audit(conn,actor['id'],'ATTENDANCE_EXPORT',actor['id'])
    headers=['Employee','Employee ID','Branch','Date','Status','Punch In','Punch Out','Working us','Payable us','Late','Manual','Working duration','Payable duration']
    if detailed:headers+=['Punch In GPS','Punch Out GPS','Map','Selfie reference (authentication required)']
    values=[]
    for r in rows:
        v=[r['employee_name'],r['employee_code'] or '',r['branch_name'] or 'Branch not recorded',str(r['date']),r['state'],str(r['punched_in_at'] or ''),str(r['punched_out_at'] or ''),r['working_duration_microseconds'],r['payable_duration_microseconds'],r['late_status'],r['manual_status'] or '',format_duration(r['working_duration_microseconds']),format_duration(r['payable_duration_microseconds'])]
        if detailed:
            loc='' if r['in_lat'] is None else f"{r['in_lat']}, {r['in_lon']}";out='' if r['out_lat'] is None else f"{r['out_lat']}, {r['out_lon']}"
            v += [loc,out,'https://maps.google.com/?q='+loc.replace(' ','') if loc else '',f"/api/v1/attendance/{r['attendance_id']}/selfie" if r['attendance_id'] else '']
        values.append(v)
    out=io.BytesIO()
    if format=='xlsx':
        from openpyxl import Workbook
        book=Workbook();sheet=book.active;sheet.title='Attendance';sheet.append(headers)
        for row in values:
            sheet.append(row)
            for c in sheet[sheet.max_row]:
                if isinstance(c.value,str):c.data_type='s'
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=24
        book.save(out);mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,KeepTogether
        from reportlab.lib.styles import getSampleStyleSheet
        from xml.sax.saxutils import escape
        styles=getSampleStyleSheet();story=[Paragraph('Attendance Report',styles['Title']),Paragraph(f'{start} to {end} | Authorized attendance records',styles['Normal']),Spacer(1,12)]
        def duration(us):
            if us is None:return 'Not recorded'
            seconds,rem=divmod(us,1000000);hours,remainder=divmod(seconds,3600);minutes,seconds=divmod(remainder,60);return f'{hours:02}:{minutes:02}:{seconds:02}.{rem:06}'
        for r,v in zip(rows,values):
            lines=[f"{v[0]} | {v[1]} | {v[2]} | {v[3]}",f"{v[4]} | Late: {v[9]} | Manual: {v[10]}",f"In: {v[5]} | Out: {v[6]}",f"Working: {duration(r['working_duration_microseconds'])} | Payable: {duration(r['payable_duration_microseconds'])}"]
            if detailed:lines += [f'{headers[i]}: {v[i]}' for i in range(11,len(v))]
            story.append(KeepTogether([Paragraph(escape(line),styles['Normal']) for line in lines]+[Spacer(1,12)]))
        if not values:story.append(Paragraph('No matching attendance records.',styles['Normal']))
        def footer(c,doc):c.setFont('Helvetica',9);c.drawRightString(550,22,f'Page {doc.page}')
        SimpleDocTemplate(out,title='Attendance Report').build(story,onFirstPage=footer,onLaterPages=footer);mime='application/pdf'
    return Response(out.getvalue(),media_type=mime,headers={'Content-Disposition':f'attachment; filename="attendance-{start}-{end}.{format}"'})
