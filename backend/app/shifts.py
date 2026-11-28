"""Role/branch scoped scheduling. Existing attendance snapshots are never updated."""
import hashlib,json
from datetime import date,time,timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Header,Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field,model_validator,field_validator
from psycopg.types.json import Jsonb
from psycopg.errors import UniqueViolation
from .db import database
from .security import admin,current_employee
from .identity import lock_identity,require_live_admin
from .authorization import require_branch
from .attendance_policy import server_clock,timezone_for
from .scheduling_rules import ScheduleContext,local_instant
from .announcements import post
router=APIRouter(prefix='/api/v1/shifts',tags=['shift management'])
class Model(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Revision(Model):
    expected_revision:int|None=Field(default=None,ge=1)
    confirm:bool=False
    reason:str=Field(default='',max_length=2000)
class Definition(Revision):
    name:str=Field(min_length=1,max_length=150)
    start_time:time
    end_time:time
    overnight:bool=False
    branch_id:UUID|None=None
    active:bool=True
    @model_validator(mode='after')
    def hours(self):
        if self.start_time.tzinfo or self.end_time.tzinfo:raise ValueError('Use branch-local times without offsets')
        if not ((not self.overnight and self.end_time>self.start_time) or (self.overnight and self.end_time<=self.start_time)):raise ValueError('Use next-day end for overnight shifts; maximum one day')
        return self
class Holiday(Revision):
    name:str=Field(min_length=1,max_length=150)
    holiday_date:date
    branch_id:UUID|None=None
    active:bool=True
class WeeklyOff(Revision):
    branch_id:UUID|None=None
    employee_id:UUID|None=None
    weekdays:list[int]=Field(default_factory=lambda:[6],max_length=7)
    effective_from:date
    effective_until:date|None=None
    active:bool=True
    @field_validator('weekdays')
    @classmethod
    def days(cls,v):
        if any(x not in range(7) for x in v):raise ValueError('Use Monday=0 through Sunday=6')
        return sorted(set(v))
    @model_validator(mode='after')
    def dates(self):
        if self.effective_until and self.effective_until<self.effective_from:raise ValueError('End before start')
        return self
class Assignment(Model):
    employee_ids:list[UUID]=Field(min_length=1,max_length=50)
    attendance_date:date
    definition_id:UUID
    expected_revisions:dict[str,int]=Field(default_factory=dict,max_length=50)
    confirm_replacement:bool=False
    reason:str=Field(default='',max_length=2000)
    work_off_override:bool=False
    start_fold:Literal[0,1]|None=None
    end_fold:Literal[0,1]|None=None
class Status(Revision):active:bool

def scope(actor,branch,creation=False):
    if actor['role']=='LOCATION_ADMIN':
        if branch is None and creation:return actor['branch_id']
        if branch!=actor['branch_id']:raise HTTPException(403,'Own-branch scheduling only; company-wide policies require Manager')
    return branch

def mutate(conn,actor):lock_identity(conn);require_live_admin(conn,actor)
def check_revision(row,body):
    if body.expected_revision!=row['revision']:raise HTTPException(409,'Schedule changed. Reload the latest version.')
    if not body.confirm:raise HTTPException(409,'Explicit confirmation required before replacing a schedule')
def load(conn,table,id,actor):
    # Table names are exclusively constants in this module.
    row=conn.execute(f'SELECT * FROM {table} WHERE id=%s FOR UPDATE',(id,)).fetchone()
    if not row:raise HTTPException(404,'Scheduling record unavailable')
    scope(actor,row['branch_id']);return row

def affected(conn,branch,employee=None):
    return conn.execute("SELECT id,branch_id FROM employees WHERE active AND role='EMPLOYEE' AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR id=%s)",(branch,branch,employee,employee)).fetchall()
def notify_rule(conn,kind,id,revision,branch,employee,payload):
    for e in affected(conn,branch,employee):
        conn.execute('INSERT INTO shift_notification_events(employee_id,event_key,payload) VALUES(%s,%s,%s) ON CONFLICT(event_key) DO NOTHING',(e['id'],f'{kind}:{id}:{revision}:{e["id"]}',Jsonb(jsonable_encoder({'kind':kind,**payload}))))
def check_off_conflicts(conn,branch,employee=None):
    rows=conn.execute('''SELECT * FROM attendance_shift_assignments WHERE active AND managed AND NOT work_off_override
      AND (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR employee_id=%s) LIMIT 10001''',(branch,branch,employee,employee)).fetchall()
    if len(rows)>10000:raise HTTPException(422,'Too many assignments to check; narrow the policy scope')
    if not rows:return
    context=ScheduleContext(conn,min(r['attendance_date'] for r in rows),max(r['attendance_date'] for r in rows))
    if any(context.off(r['employee_id'],r['branch_id'],r['attendance_date']) for r in rows):raise HTTPException(409,'Existing shifts conflict with this day off. Explicitly record work-on-off overrides or cancel those shifts first.')

@router.get('/definitions')
def definitions(include_inactive:bool=False,branch_id:UUID|None=None,actor=Depends(admin)):
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:
        require_live_admin(conn,actor)
        return conn.execute('SELECT * FROM shift_definitions WHERE (%s OR active) AND (%s::uuid IS NULL OR branch_id IS NULL OR branch_id=%s) ORDER BY lower(name),id',(include_inactive,branch_id,branch_id)).fetchall()

def save_definition(body,actor,id=None):
    try:
        with database() as conn:
            mutate(conn,actor);branch=scope(actor,body.branch_id,creation=id is None)
            if branch:require_branch(conn,branch)
            if id:
                old=load(conn,'shift_definitions',id,actor);check_revision(old,body)
                if old['branch_id']!=branch:raise HTTPException(409,'Definition scope is permanent; create another definition instead')
                return conn.execute('UPDATE shift_definitions SET name=%s,start_time=%s,end_time=%s,overnight=%s,active=%s,revision=revision+1,updated_by=%s,change_reason=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(body.name,body.start_time,body.end_time,body.overnight,body.active,actor['id'],body.reason,id)).fetchone()
            return conn.execute('INSERT INTO shift_definitions(name,start_time,end_time,overnight,active,branch_id,updated_by) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *',(body.name,body.start_time,body.end_time,body.overnight,body.active,branch,actor['id'])).fetchone()
    except UniqueViolation:raise HTTPException(409,'Shift name is already registered in this scope')
@router.post('/definitions',status_code=201)
def create_definition(body:Definition,actor=Depends(admin)):return save_definition(body,actor)
@router.put('/definitions/{id}')
def edit_definition(id:UUID,body:Definition,actor=Depends(admin)):return save_definition(body,actor,id)
@router.post('/definitions/{id}/status')
def definition_status(id:UUID,body:Status,actor=Depends(admin)):
    with database() as conn:old=load(conn,'shift_definitions',id,actor)
    values={k:old[k] for k in ('name','start_time','end_time','overnight','branch_id')};values.update(body.model_dump());return save_definition(Definition(**values),actor,id)

@router.post('/assignments',status_code=201)
def assign(body:Assignment,key:UUID=Header(alias='Idempotency-Key'),actor=Depends(admin)):
    if len(set(body.employee_ids))!=len(body.employee_ids):raise HTTPException(422,'Select each employee once')
    hashed=hashlib.sha256(json.dumps(body.model_dump(mode='json'),sort_keys=True).encode()).hexdigest()
    with database() as conn:
        mutate(conn,actor);oldcmd=conn.execute('SELECT * FROM scheduling_commands WHERE actor_id=%s AND operation_key=%s',(actor['id'],key)).fetchone()
        if oldcmd:
            if oldcmd['request_hash']!=hashed:raise HTTPException(409,'Operation key belongs to another assignment request')
            return oldcmd['response']
        definition=conn.execute('SELECT * FROM shift_definitions WHERE id=%s AND active',(body.definition_id,)).fetchone()
        if not definition:raise HTTPException(422,'Select an active shift definition')
        people=[]
        for employee in sorted(body.employee_ids,key=str):
            p=conn.execute("SELECT id,branch_id,active FROM employees WHERE id=%s AND role='EMPLOYEE' FOR UPDATE",(employee,)).fetchone()
            if not p or actor['role']=='LOCATION_ADMIN' and p['branch_id']!=actor['branch_id']:raise HTTPException(404,'Employee unavailable')
            if not p['active']:raise HTTPException(409,'Disabled employees cannot receive new assignments')
            require_branch(conn,p['branch_id'])
            if definition['branch_id'] not in (None,p['branch_id']):raise HTTPException(403,'Shift definition is outside employee branch')
            people.append(p)
        context=ScheduleContext(conn,body.attendance_date,body.attendance_date);result=[]
        for p in people:
            old=conn.execute('SELECT * FROM attendance_shift_assignments WHERE employee_id=%s AND attendance_date=%s FOR UPDATE',(p['id'],body.attendance_date)).fetchone()
            if old:
                if not body.confirm_replacement or body.expected_revisions.get(str(p['id']))!=old['revision'] or not body.reason:raise HTTPException(409,'Assignment exists. Reload and explicitly confirm replacement with a reason and its current revision.')
                scope(actor,old['branch_id'])
                if old['branch_id']!=p['branch_id']:raise HTTPException(409,'Historical branch assignment requires explicit transfer reconciliation')
            if context.off(p['id'],p['branch_id'],body.attendance_date) and not body.work_off_override:raise HTTPException(409,'This is a Weekly Off/Holiday. An explicit work-on-off override and reason are required.')
            if body.work_off_override and not body.reason:raise HTTPException(422,'Explain the work-on-off override')
            zone=timezone_for(conn,p['branch_id']);start=local_instant(body.attendance_date,definition['start_time'],zone,body.start_fold)
            end=local_instant(body.attendance_date+timedelta(days=int(definition['overnight'])),definition['end_time'],zone,body.end_fold)
            if end<=start:raise HTTPException(422,'Shift end must follow its start')
            if conn.execute('SELECT 1 FROM attendance_shift_assignments WHERE employee_id=%s AND active AND attendance_date<>%s AND starts_at<%s AND ends_at>%s',(p['id'],body.attendance_date,end,start)).fetchone():raise HTTPException(409,'This shift overlaps another active assignment')
            if old:
                row=conn.execute('''UPDATE attendance_shift_assignments SET definition_id=%s,label=%s,starts_at=%s,ends_at=%s,timezone=%s,active=true,revision=revision+1,
                 managed=true,work_off_override=%s,updated_by=%s,change_reason=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *''',(definition['id'],definition['name'],start,end,zone,body.work_off_override,actor['id'],body.reason,old['id'])).fetchone()
            else:
                row=conn.execute('''INSERT INTO attendance_shift_assignments(employee_id,attendance_date,branch_id,label,starts_at,ends_at,definition_id,timezone,work_off_override,updated_by,change_reason)
                 VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',(p['id'],body.attendance_date,p['branch_id'],definition['name'],start,end,definition['id'],zone,body.work_off_override,actor['id'],body.reason)).fetchone()
            result.append(row)
        response=jsonable_encoder({'assignments':result});conn.execute('INSERT INTO scheduling_commands(actor_id,operation_key,request_hash,response) VALUES(%s,%s,%s,%s)',(actor['id'],key,hashed,Jsonb(response)));return response

@router.post('/assignments/{id}/cancel')
def cancel_assignment(id:UUID,body:Revision,actor=Depends(admin)):
    with database() as conn:
        mutate(conn,actor);row=load(conn,'attendance_shift_assignments',id,actor);check_revision(row,body)
        if not body.reason:raise HTTPException(422,'Cancellation reason required')
        return conn.execute('UPDATE attendance_shift_assignments SET active=false,revision=revision+1,updated_by=%s,change_reason=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(actor['id'],body.reason,id)).fetchone()

@router.get('/holidays')
def holidays(start:date,end:date,branch_id:UUID|None=None,actor=Depends(current_employee)):
    if end<start or (end-start).days>366:raise HTTPException(422,'Choose an ordered range of at most 367 days')
    if actor['role']!='MANAGER':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:return conn.execute('SELECT * FROM scheduled_holidays WHERE holiday_date BETWEEN %s AND %s AND (%s::uuid IS NULL OR branch_id IS NULL OR branch_id=%s) ORDER BY holiday_date,id',(start,end,branch_id,branch_id)).fetchall()

# Official Government of India gazetted holidays (DoPT O.M. 12/2/2023-JCA dated 16 July 2026).
# HR adds state or company holidays on top of these.
INDIA_HOLIDAYS={
 2026:[('2026-12-25','Christmas Day')],
 2027:[('2027-01-26','Republic Day'),('2027-03-10','Id-ul-Fitr'),('2027-03-23','Holi'),('2027-03-26','Good Friday'),
       ('2027-04-15','Ram Navami'),('2027-04-19','Mahavir Jayanti'),('2027-05-17','Id-ul-Zuha (Bakrid)'),('2027-05-20','Buddha Purnima'),
       ('2027-06-16','Muharram'),('2027-08-15','Independence Day / Milad-un-Nabi'),('2027-08-25','Janmashtami'),
       ('2027-10-02',"Mahatma Gandhi's Birthday"),('2027-10-09','Dussehra'),('2027-10-29','Diwali (Deepavali)'),
       ('2027-11-14',"Guru Nanak's Birthday"),('2027-12-25','Christmas Day')],
}
class HolidayImport(Model):
    year:int=Field(ge=2026,le=2100)
    branch_id:UUID|None=None

@router.get('/holidays/presets')
def holiday_presets(year:int=Query(ge=2026,le=2100),actor=Depends(admin)):
    return [{'holiday_date':d,'name':n} for d,n in INDIA_HOLIDAYS.get(year,[])]

@router.post('/holidays/import')
def import_holidays(body:HolidayImport,actor=Depends(admin)):
    """Adds the official India list in one go; dates that already have a holiday are skipped. One announcement for all."""
    items=INDIA_HOLIDAYS.get(body.year)
    if not items:raise HTTPException(404,'No official list is available for that year yet')
    added=[];skipped=[]
    for d,n in items:
        try:
            save_holiday(Holiday(name=n,holiday_date=date.fromisoformat(d),branch_id=body.branch_id,reason='India official holiday list'),actor,quiet=True);added.append(n)
        except HTTPException:skipped.append(n)
    if added:
        with database() as conn:
            mutate(conn,actor);branch=scope(actor,body.branch_id,creation=True)
            lines='\n'.join(f"{date.fromisoformat(d).strftime('%a %d %b')} - {n}" for d,n in items if n in added)
            post(conn,actor['id'],f'Holiday list {body.year}',lines,'HOLIDAY',branch,server_clock(conn),pinned=True)
    return {'added':len(added),'skipped':len(skipped)}

def save_holiday(body,actor,id=None,quiet=False):
    try:
        with database() as conn:
            mutate(conn,actor);branch=scope(actor,body.branch_id,creation=id is None)
            if branch:require_branch(conn,branch)
            if id:
                old=load(conn,'scheduled_holidays',id,actor);check_revision(old,body)
                if old['branch_id']!=branch:raise HTTPException(409,'Holiday scope cannot change')
                row=conn.execute('UPDATE scheduled_holidays SET name=%s,holiday_date=%s,active=%s,revision=revision+1,updated_by=%s,change_reason=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(body.name,body.holiday_date,body.active,actor['id'],body.reason,id)).fetchone()
            else:row=conn.execute('INSERT INTO scheduled_holidays(name,holiday_date,branch_id,active,updated_by,change_reason) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(body.name,body.holiday_date,branch,body.active,actor['id'],body.reason)).fetchone()
            check_off_conflicts(conn,branch)
            if quiet:return row
            notify_rule(conn,'HOLIDAY_CHANGED',row['id'],row['revision'],branch,None,{'date':body.holiday_date,'active':body.active})
            if id is None and body.active:
                # Every new holiday is announced to everyone in scope (the holiday notification itself is sent above).
                post(conn,actor['id'],f'Holiday: {body.name}',body.holiday_date.strftime('%A, %d %B %Y')+'. Enjoy the day off!','HOLIDAY',branch,server_clock(conn),holiday_id=row['id'],notify=False)
            return row
    except UniqueViolation:raise HTTPException(409,'An active holiday already exists for that date and scope')
@router.post('/holidays',status_code=201)
def create_holiday(body:Holiday,actor=Depends(admin)):return save_holiday(body,actor)
@router.put('/holidays/{id}')
def edit_holiday(id:UUID,body:Holiday,actor=Depends(admin)):return save_holiday(body,actor,id)

@router.get('/weekly-offs')
def weekly_offs(branch_id:UUID|None=None,actor=Depends(admin)):
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:return conn.execute('SELECT * FROM weekly_off_policies WHERE (%s::uuid IS NULL OR branch_id IS NULL OR branch_id=%s) ORDER BY effective_from DESC,id',(branch_id,branch_id)).fetchall()

def save_weekly(body,actor,id=None):
    with database() as conn:
        mutate(conn,actor);branch=scope(actor,body.branch_id,creation=id is None)
        if branch:require_branch(conn,branch)
        if body.employee_id:
            p=conn.execute("SELECT branch_id,active FROM employees WHERE id=%s AND role='EMPLOYEE'",(body.employee_id,)).fetchone()
            if not p or p['branch_id']!=branch or not p['active']:raise HTTPException(404,'Active employee unavailable in selected branch')
        if body.active and conn.execute('''SELECT 1 FROM weekly_off_policies WHERE active AND id IS DISTINCT FROM %s AND branch_id IS NOT DISTINCT FROM %s AND employee_id IS NOT DISTINCT FROM %s
          AND effective_from<=COALESCE(%s::date,'infinity'::date) AND COALESCE(effective_until,'infinity'::date)>=%s''',(id,branch,body.employee_id,body.effective_until,body.effective_from)).fetchone():raise HTTPException(409,'An effective weekly-off policy already covers this scope/date range. Edit it explicitly.')
        if id:
            old=load(conn,'weekly_off_policies',id,actor);check_revision(old,body)
            if (old['branch_id'],old['employee_id'])!=(branch,body.employee_id):raise HTTPException(409,'Weekly-off scope is permanent')
            row=conn.execute('UPDATE weekly_off_policies SET weekdays=%s,effective_from=%s,effective_until=%s,active=%s,revision=revision+1,updated_by=%s,change_reason=%s,updated_at=clock_timestamp() WHERE id=%s RETURNING *',(body.weekdays,body.effective_from,body.effective_until,body.active,actor['id'],body.reason,id)).fetchone()
        else:row=conn.execute('INSERT INTO weekly_off_policies(branch_id,employee_id,weekdays,effective_from,effective_until,active,updated_by,change_reason) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(branch,body.employee_id,body.weekdays,body.effective_from,body.effective_until,body.active,actor['id'],body.reason)).fetchone()
        check_off_conflicts(conn,branch,body.employee_id)
        notify_rule(conn,'WEEKLY_OFF_CHANGED',row['id'],row['revision'],branch,body.employee_id,{'effective_from':body.effective_from,'effective_until':body.effective_until,'active':body.active});return row
@router.post('/weekly-offs',status_code=201)
def create_weekly(body:WeeklyOff,actor=Depends(admin)):return save_weekly(body,actor)
@router.put('/weekly-offs/{id}')
def edit_weekly(id:UUID,body:WeeklyOff,actor=Depends(admin)):return save_weekly(body,actor,id)

def schedule_rows(conn,actor,start,end,employee_id=None,branch_id=None,offset=0,limit=50,include_inactive=False):
    if end<start or (end-start).days>92:raise HTTPException(422,'Choose a range of at most 93 days')
    if actor['role']=='EMPLOYEE':
        if employee_id and employee_id!=actor['id']:raise HTTPException(403,'Own shift information only')
        employee_id=actor['id'];branch_id=actor['branch_id']
    elif actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    people=conn.execute("""SELECT e.id,e.name,e.employee_code,e.branch_id,b.name AS branch_name FROM employees e LEFT JOIN branches b ON b.id=e.branch_id
      WHERE e.role='EMPLOYEE' AND (%s OR e.active) AND (%s::uuid IS NULL OR e.id=%s) AND (%s::uuid IS NULL OR e.branch_id=%s)
      ORDER BY lower(e.name),e.id LIMIT %s OFFSET %s""",(include_inactive,employee_id,employee_id,branch_id,branch_id,limit+1,offset)).fetchall()
    if employee_id and not people:raise HTTPException(404,'Employee schedule unavailable')
    context=ScheduleContext(conn,start,end);rows=[]
    for p in people[:limit]:
        assigned={r['attendance_date']:r for r in conn.execute('SELECT * FROM attendance_shift_assignments WHERE employee_id=%s AND attendance_date BETWEEN %s AND %s',(p['id'],start,end))}
        snapshots={r['day']:r for r in conn.execute("SELECT COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date) AS day,shift_start_at,shift_end_at,shift_label FROM attendance WHERE employee_id=%s AND COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date) BETWEEN %s AND %s AND (%s::uuid IS NULL OR branch_id=%s) ORDER BY punched_in_at",(p['id'],start,end,actor['branch_id'] if actor['role']=='LOCATION_ADMIN' else None,actor['branch_id'] if actor['role']=='LOCATION_ADMIN' else None))}
        day=start;days=[]
        while day<=end:
            a=assigned.get(day);off=context.off(p['id'],p['branch_id'],day)
            if a and actor['role']=='LOCATION_ADMIN' and a['branch_id']!=actor['branch_id']:a=None
            days.append({'date':day,'kind':'SHIFT' if a and a['active'] else off['kind'] if off else 'NO_SHIFT','off':off,'assignment':a,'attendance_snapshot':snapshots.get(day),'interpretation_frozen':day in snapshots})
            day+=timedelta(days=1)
        rows.append({**p,'days':days})
    return {'records':rows,'has_more':len(people)>limit,'start':start,'end':end}

@router.get('/schedule')
def schedule(start:date,end:date,employee_id:UUID|None=None,branch_id:UUID|None=None,offset:int=Query(0,ge=0),limit:int=Query(25,ge=1,le=50),include_inactive:bool=False,actor=Depends(current_employee)):
    with database() as conn:return schedule_rows(conn,actor,start,end,employee_id,branch_id,offset,limit,include_inactive)

@router.get('/me/today')
def today(actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        stamp=server_clock(conn);zone=timezone_for(conn,actor['branch_id']);day=stamp.astimezone(ZoneInfo(zone)).date()
        row=schedule_rows(conn,actor,day,day)['records'][0]['days'][0];return {'server_time':stamp,'timezone':zone,**row}

@router.get('/me/events')
def own_events(after:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        rows=conn.execute('SELECT * FROM shift_notification_events WHERE employee_id=%s AND seq>%s ORDER BY seq LIMIT %s',(actor['id'],after,limit+1)).fetchall();return {'events':rows[:limit],'has_more':len(rows)>limit}

@router.get('/me/sync')
def own_sync(cursor:int=Query(-1,ge=-1),actor=Depends(current_employee)):
    if actor['role']!='EMPLOYEE':raise HTTPException(403,'Employee access required')
    with database() as conn:
        stamp=server_clock(conn);zone=timezone_for(conn,actor['branch_id']);day=stamp.astimezone(ZoneInfo(zone)).date()
        assignments=conn.execute('SELECT * FROM attendance_shift_assignments WHERE employee_id=%s AND active AND starts_at>%s AND attendance_date<=%s ORDER BY starts_at',(actor['id'],stamp,day+timedelta(days=45))).fetchall()
        maximum=conn.execute('SELECT COALESCE(max(seq),0) AS n FROM shift_notification_events WHERE employee_id=%s',(actor['id'],)).fetchone()['n']
        events=conn.execute('SELECT seq,id,payload,created_at FROM shift_notification_events WHERE employee_id=%s AND seq>%s ORDER BY seq LIMIT 100',(actor['id'],cursor)).fetchall() if cursor>=0 else []
        return {'employee_id':actor['id'],'server_time':stamp,'assignments':assignments,'events':events,'next_cursor':events[-1]['seq'] if events else maximum,'has_more':bool(events and events[-1]['seq']<maximum)}

@router.get('/history')
def history(entity_id:UUID|None=None,branch_id:UUID|None=None,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),actor=Depends(admin)):
    if actor['role']=='LOCATION_ADMIN':
        if branch_id and branch_id!=actor['branch_id']:raise HTTPException(403,'Branch access denied')
        branch_id=actor['branch_id']
    with database() as conn:
        rows=conn.execute('SELECT * FROM scheduling_history WHERE (%s::uuid IS NULL OR branch_id=%s) AND (%s::uuid IS NULL OR entity_id=%s) ORDER BY changed_at DESC,id LIMIT %s OFFSET %s',(branch_id,branch_id,entity_id,entity_id,limit+1,offset)).fetchall();return {'records':rows[:limit],'has_more':len(rows)>limit}
