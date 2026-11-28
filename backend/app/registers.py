"""Step 7: monthly Excel registers for HR/Admin (own branch) and the Manager (all or one branch).

attendance     employee x day grid (P, H, S, A, CL/SL/EL/LOP, HO, OFF) with totals
leave          leave requests in the month + balances for the year
late-absent    every late or absent day
branch-summary per branch: staff, present, late, absent, leave, LOP, attendance %
"""
import calendar,io
from collections import defaultdict
from datetime import date,timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Query,Response
from .db import database
from .security import admin,audit
from .identity import require_live_admin
from .correction_policy import organization_today
from .attendance_management import daily_data,check_scope

router=APIRouter(prefix='/api/v1/registers',tags=['registers'])
CODES={'PRESENT':'P','WORKING':'P','OFF_DAY_WORK':'P','HALF_DAY':'H','SHORT_DAY':'S','ABSENT':'A','INCOMPLETE':'I','HOLIDAY':'HO','OFF':'OFF','NOT_PUNCHED_IN':'-'}
WORKED=('PRESENT','WORKING','OFF_DAY_WORK','HALF_DAY','SHORT_DAY','INCOMPLETE')
IST=ZoneInfo('Asia/Kolkata')
MIME='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

def code(r):
    if r.get('day_status')=='ON_LEAVE':
        lv=r.get('leave') or {}
        return (lv.get('kind') or 'L')+('½' if lv.get('half') not in (None,'NONE') else '')
    return CODES.get(r.get('day_status'),'-')

def month_days(month,today):
    first=date(int(month[:4]),int(month[5:]),1);last=first.replace(day=calendar.monthrange(first.year,first.month)[1])
    if first>today.replace(day=1):raise HTTPException(422,'Choose this month or an earlier one.')
    return first,last,[first+timedelta(days=i) for i in range((min(last,today)-first).days+1)]

def book(sheets):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb=Workbook();wb.remove(wb.active)
    for title,headers,rows in sheets:
        ws=wb.create_sheet(title[:31]);ws.append(headers)
        for c in ws[1]:c.font=Font(bold=True)
        for row in rows:
            ws.append(row)
            for c in ws[ws.max_row]:
                if isinstance(c.value,str):c.data_type='s'  # never a formula
        ws.freeze_panes='A2'
        if rows:ws.auto_filter.ref=ws.dimensions
        for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=max(6,min(40,max(len(str(c.value or '')) for c in col)+2))
    out=io.BytesIO();wb.save(out);return out.getvalue()

def collect(conn,actor,branch,days):
    """daily_data per day, scoped (HR/Admin: own branch only). Returns {day: rows}."""
    return {d:daily_data(conn,actor,d,branch) for d in days}

def attendance_sheet(by_day,first,last):
    people={};grid=defaultdict(dict)
    for d,rows in by_day.items():
        for r in rows:
            people.setdefault(r['employee_id'],r);grid[r['employee_id']][d]=r
    n=(last-first).days+1;all_days=[first+timedelta(days=i) for i in range(n)]
    headers=['Employee','Employee ID','Branch',*[str(d.day) for d in all_days],'Present','Half','Absent','Leave','LOP','Late']
    rows=[]
    for id,p in sorted(people.items(),key=lambda kv:kv[1]['employee_name'].lower()):
        cells=grid[id];values=[code(cells[d]) if d in cells else '' for d in all_days];rs=list(cells.values())
        leave=sum(0.5 if (r.get('leave') or {}).get('half') not in (None,'NONE') else 1 for r in rs if r.get('day_status')=='ON_LEAVE' and (r.get('leave') or {}).get('kind')!='LOP')
        lop=sum(0.5 if (r.get('leave') or {}).get('half') not in (None,'NONE') else 1 for r in rs if r.get('day_status')=='ON_LEAVE' and (r.get('leave') or {}).get('kind')=='LOP')
        rows.append([p['employee_name'],p['employee_code'] or '',p['branch_name'] or '',*values,
            sum(r['day_status'] in ('PRESENT','WORKING','OFF_DAY_WORK') for r in rs),sum(r['day_status'] in ('HALF_DAY','SHORT_DAY') for r in rs),
            sum(r['day_status']=='ABSENT' for r in rs),leave,lop,sum(r.get('late_status')=='LATE' for r in rs)])
    legend=[['P','Present'],['H','Half day'],['S','Short day'],['A','Absent'],['I','Incomplete (no punch out)'],['CL/SL/EL','Paid leave'],['LOP','Loss of pay (unpaid)'],['½','Half-day leave'],['HO','Holiday'],['OFF','Weekly off'],['-','Not punched / no record']]
    return [('Attendance register',headers,rows),('Legend',['Code','Meaning'],legend)]

def late_absent_sheet(by_day):
    rows=[]
    for d,items in sorted(by_day.items()):
        for r in items:
            if r.get('late_status')=='LATE' or r.get('day_status')=='ABSENT':
                late=None
                if r.get('late_status')=='LATE' and r.get('punched_in_at') and r.get('shift_start_at'):late=max(0,int((r['punched_in_at']-r['shift_start_at']).total_seconds()//60))
                rows.append([str(d),r['employee_name'],r['employee_code'] or '',r['branch_name'] or '','Absent' if r.get('day_status')=='ABSENT' else 'Late',
                    r.get('shift_label') or '',r['shift_start_at'].astimezone(IST).strftime('%H:%M') if r.get('shift_start_at') else '',
                    r['punched_in_at'].astimezone(IST).strftime('%H:%M') if r.get('punched_in_at') else '',late])
    return [('Late and absent',['Date','Employee','Employee ID','Branch','Type','Shift','Shift start','Punch in','Minutes late'],rows)]

def branch_sheet(by_day):
    agg=defaultdict(lambda:{'staff':set(),'present':0,'late':0,'absent':0,'leave':0.0,'lop':0.0,'working':0})
    for items in by_day.values():
        for r in items:
            if not r.get('active'):continue
            a=agg[r['branch_name'] or 'No branch'];a['staff'].add(r['employee_id']);status=r.get('day_status')
            half=0.5 if (r.get('leave') or {}).get('half') not in (None,'NONE') else 1
            if status not in ('HOLIDAY','OFF','NOT_PUNCHED_IN'):a['working']+=1
            if status in WORKED:a['present']+=1
            if r.get('late_status')=='LATE':a['late']+=1
            if status=='ABSENT':a['absent']+=1
            if status=='ON_LEAVE':a['lop' if (r.get('leave') or {}).get('kind')=='LOP' else 'leave']+=half
    rows=[[name,len(a['staff']),a['present'],a['late'],a['absent'],a['leave'],a['lop'],round(a['present']*100/a['working'],1) if a['working'] else None] for name,a in sorted(agg.items())]
    return [('Branch summary',['Branch','Staff','Present days','Late days','Absent days','Leave days','LOP days','Attendance %'],rows)]

def leave_sheets(conn,actor,branch,first,last):
    from .leave import SELECT,balances,KINDS as leave_policy_kinds
    rows=conn.execute(SELECT+" WHERE r.start_date<=%s AND r.end_date>=%s AND (%s::uuid IS NULL OR r.branch_id=%s) ORDER BY e.name,r.start_date",(last,first,branch,branch)).fetchall()
    requests=[[r['employee_name'],r['employee_code'] or '',r['branch_name'] or '',r['kind'],str(r['start_date']),str(r['end_date']),
               {'NONE':'','FIRST':'First half','SECOND':'Second half'}[r['half']],float(r['days']),r['status'].title(),r['reason'],r['decided_by_name'] or '',r['decision_note'] or ''] for r in rows]
    people=conn.execute("SELECT e.id,e.name,e.employee_code,b.name AS branch_name FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE e.active AND e.role IN ('EMPLOYEE','LOCATION_ADMIN') AND (%s::uuid IS NULL OR e.branch_id=%s) ORDER BY e.name",(branch,branch)).fetchall()
    out=[]
    for p in people:
        b=balances(conn,p['id'],first.year)
        out.append([p['name'],p['employee_code'] or '',p['branch_name'] or '',*[float(b[k]['available']) for k in leave_policy_kinds],*[float(b[k]['used']) for k in leave_policy_kinds],float(b['LOP']['used'])])
    return [('Leave requests',['Employee','Employee ID','Branch','Type','From','To','Half day','Days','Status','Reason','Decided by','Note'],requests),
            (f'Balances {first.year}',['Employee','Employee ID','Branch','CL left','SL left','EL left','CL used','SL used','EL used','LOP used'],out)]

@router.get('/{kind}.xlsx')
def download(kind:Literal['attendance','leave','late-absent','branch-summary'],month:str=Query(pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),branch_id:UUID|None=None,actor=Depends(admin)):
    with database() as conn:
        require_live_admin(conn,actor);branch=check_scope(actor,branch_id)
        first,last,days=month_days(month,organization_today(conn))
        if kind=='leave':sheets=leave_sheets(conn,actor,branch,first,last)
        else:
            by_day=collect(conn,actor,branch,days)
            sheets=attendance_sheet(by_day,first,last) if kind=='attendance' else late_absent_sheet(by_day) if kind=='late-absent' else branch_sheet(by_day)
        audit(conn,actor['id'],'REGISTER_EXPORT_'+kind.upper().replace('-','_'),actor['id'])
    return Response(book(sheets),media_type=MIME,headers={'Content-Disposition':f'attachment; filename="{kind}-{month}.xlsx"'})
