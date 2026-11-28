"""Announcements, automatic birthday wishes and the home feed (holidays, birthdays, news)."""
from datetime import date,datetime,time,timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field
from .db import database
from .security import current_employee,admin,audit
from .identity import lock_identity,require_live_admin
from .authorization import require_branch
from .tasks import live
from .attendance_policy import server_clock

router=APIRouter(prefix='/api/v1/announcements',tags=['announcements'])
ZONE=ZoneInfo('Asia/Kolkata')

class AnnouncementInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    title:str=Field(min_length=1,max_length=150)
    body:str=Field(default='',max_length=4000)
    category:Literal['GENERAL','HOLIDAY','POLICY','EVENT','URGENT']='GENERAL'
    branch_id:UUID|None=None  # None = all branches (Manager only)
    pinned:bool=False
    expires_on:date|None=None

class PinInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    pinned:bool

def today_ist(conn):
    return server_clock(conn).astimezone(ZONE).date()

def notify_people(conn,kind,reference,target,key,branch,stamp,skip=None):
    """In-app notification to every active person in scope (all branches when branch is None)."""
    people=conn.execute('SELECT id,role,branch_id FROM employees WHERE active AND (%s::uuid IS NULL OR branch_id=%s)',(branch,branch)).fetchall()
    for p in people:
        if p['id']==skip:continue
        audience='EMPLOYEE' if p['role']=='EMPLOYEE' else 'MANAGEMENT'
        conn.execute('SELECT notify_user(%s,%s,%s,%s,%s,%s,%s,%s)',(p['id'],kind,reference,target,key,audience,p['branch_id'],stamp))

def post(conn,actor_id,title,body,category,branch,stamp,pinned=False,expires_at=None,holiday_id=None,notify=True):
    row=conn.execute('''INSERT INTO announcements(category,title,body,branch_id,pinned,holiday_id,created_by,created_at,expires_at)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',(category,title,body,branch,pinned,holiday_id,actor_id,stamp,expires_at)).fetchone()
    if notify:notify_people(conn,'ANNOUNCEMENT',row['id'],'Announcements',f"announcement:{row['id']}",branch,stamp,skip=actor_id)
    return row

def birthdays_on(conn,day):
    """Active people whose birthday is on this day (29 Feb birthdays are celebrated on 28 Feb in other years)."""
    leap=day.month==2 and day.day==28 and not (day.year%4==0 and (day.year%100!=0 or day.year%400==0))
    return conn.execute('''SELECT id,name,branch_id FROM employees WHERE active AND date_of_birth IS NOT NULL AND
      ((extract(month FROM date_of_birth)=%s AND extract(day FROM date_of_birth)=%s) OR (%s AND extract(month FROM date_of_birth)=2 AND extract(day FROM date_of_birth)=29))
      ORDER BY name''',(day.month,day.day,leap)).fetchall()

def ensure_birthdays(conn):
    """Automatic, once per person per year: a wish to the birthday person and a heads-up to everyone else."""
    day=today_ist(conn);stamp=server_clock(conn)
    for b in birthdays_on(conn,day):
        role=conn.execute('SELECT role FROM employees WHERE id=%s',(b['id'],)).fetchone()['role']
        conn.execute('SELECT notify_user(%s,%s,%s,%s,%s,%s,%s,%s)',(b['id'],'BIRTHDAY_WISH',b['id'],'Celebrations',f"birthday-wish:{b['id']}:{day.year}",'EMPLOYEE' if role=='EMPLOYEE' else 'MANAGEMENT',b['branch_id'],stamp))
        notify_people(conn,'BIRTHDAY_TODAY',b['id'],'Celebrations',f"birthday:{b['id']}:{day.year}",None,stamp,skip=b['id'])

def visible_sql(actor):
    if actor['role']=='MANAGER':return 'TRUE',()
    return '(a.branch_id IS NULL OR a.branch_id=%s)',(actor['branch_id'],)

def feed(conn,actor,limit):
    condition,args=visible_sql(actor)
    return conn.execute(f'''SELECT a.id,a.category,a.title,a.body,a.branch_id,b.name AS branch_name,a.pinned,a.created_at,a.expires_at,e.name AS posted_by
      FROM announcements a JOIN employees e ON e.id=a.created_by LEFT JOIN branches b ON b.id=a.branch_id
      WHERE a.removed_at IS NULL AND (a.expires_at IS NULL OR a.expires_at>clock_timestamp()) AND {condition}
      ORDER BY a.pinned DESC,a.created_at DESC LIMIT %s''',(*args,limit)).fetchall()

@router.get('')
def listing(limit:int=Query(50,ge=1,le=200),actor=Depends(current_employee)):
    with database() as conn:
        actor=live(conn,actor)
        return feed(conn,actor,limit)

@router.post('',status_code=201)
def create(body:AnnouncementInput,actor=Depends(admin)):
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor)
        branch=body.branch_id
        if actor['role']=='LOCATION_ADMIN':
            if branch is None:branch=actor['branch_id']
            if branch!=actor['branch_id']:raise HTTPException(403,'Own-branch announcements only; company-wide announcements require Manager')
        if branch:require_branch(conn,branch)
        stamp=server_clock(conn)
        expires=datetime.combine(body.expires_on+timedelta(days=1),time.min,ZONE) if body.expires_on else None
        if expires and expires<=stamp:raise HTTPException(422,'The end date must be today or later')
        row=post(conn,actor['id'],body.title,body.body,body.category,branch,stamp,body.pinned,expires)
        audit(conn,actor['id'],'ANNOUNCEMENT_POSTED',row['id'])
        return row

def owned(conn,actor,id):
    row=conn.execute('SELECT * FROM announcements WHERE id=%s AND removed_at IS NULL FOR UPDATE',(id,)).fetchone()
    if not row:raise HTTPException(404,'Announcement unavailable')
    if actor['role']=='LOCATION_ADMIN' and row['branch_id']!=actor['branch_id']:raise HTTPException(403,'Own-branch announcements only')
    return row

@router.put('/{id}/pin')
def pin(id:UUID,body:PinInput,actor=Depends(admin)):
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);owned(conn,actor,id)
        return conn.execute('UPDATE announcements SET pinned=%s WHERE id=%s RETURNING *',(body.pinned,id)).fetchone()

@router.delete('/{id}')
def remove(id:UUID,actor=Depends(admin)):
    with database() as conn:
        lock_identity(conn);require_live_admin(conn,actor);owned(conn,actor,id)
        conn.execute('UPDATE announcements SET removed_at=clock_timestamp(),removed_by=%s WHERE id=%s',(actor['id'],id))
        audit(conn,actor['id'],'ANNOUNCEMENT_REMOVED',id)
        return {'removed':True}

@router.get('/home')
def home(actor=Depends(current_employee)):
    """One call for the home screen: birthdays today and coming up, next holidays and the latest news."""
    with database() as conn:
        actor=live(conn,actor)
        ensure_birthdays(conn)
        day=today_ist(conn)
        today=[{'employee_id':b['id'],'name':b['name'],'is_me':b['id']==actor['id']} for b in birthdays_on(conn,day)]
        upcoming=[]
        for n in range(1,31):
            d=day+timedelta(days=n)
            upcoming+=[{'employee_id':b['id'],'name':b['name'],'date':d} for b in birthdays_on(conn,d)]
        branch=None if actor['role']=='MANAGER' else actor['branch_id']
        holidays=conn.execute('''SELECT h.id,h.name,h.holiday_date,h.branch_id,b.name AS branch_name FROM scheduled_holidays h LEFT JOIN branches b ON b.id=h.branch_id
          WHERE h.active AND h.holiday_date>=%s AND (%s::uuid IS NULL OR h.branch_id IS NULL OR h.branch_id=%s) ORDER BY h.holiday_date,h.name LIMIT 5''',(day,branch,branch)).fetchall()
        return {'today':day,'my_birthday':any(b['is_me'] for b in today),'birthdays_today':today,'upcoming_birthdays':upcoming[:10],
                'holidays':holidays,'announcements':feed(conn,actor,5)}
