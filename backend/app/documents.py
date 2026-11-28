"""v2 Phase 1: employee journey, document vault, relieving with automatic letters, public verification.

Access rules (server-side, every request):
- Manager: every employee and branch.
- Location HR/Admin: employees of their own branch only; never payslips (no salary access).
- Employee: their own journey and documents only; never other employees' records.
Relieving: the Manager (any branch) or the Location HR/Admin (own branch only), confirmed 26 Nov 2026.
"""
import hashlib
import secrets
from datetime import date, datetime
from html import escape
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from . import letters_pdf
from .branding import letter_company as company_name
from .db import database
from .identity import lock_identity
from .security import audit, current_employee
from .tasks import live

router = APIRouter(prefix='/api/v2', tags=['v2 documents and relieving'])
public_router = APIRouter(prefix='/api/v2', tags=['public document verification'])

Category = Literal['JOINING', 'EMPLOYMENT', 'PAYROLL', 'SERVICE', 'EXIT']
MANAGEMENT = ('MANAGER', 'LOCATION_ADMIN')
UPLOAD_TITLES = {
    'PHOTO': 'Employee photograph',
    'RESUME': 'Resume',
    'EDUCATION': 'Educational certificate',
    'EXPERIENCE': 'Previous experience certificate',
    'OTHER': 'Other employment document',
}
GENERATED_TITLES = {'RELIEVING_LETTER': 'Relieving letter', 'EXPERIENCE_LETTER': 'Experience certificate'}
SERVICE_LIMIT = 200


def scoped_employee(conn, actor, employee_id, lock=False):
    """The employee row if the actor may see it; 404 otherwise (no existence leak)."""
    row = conn.execute(
        'SELECT e.id,e.name,e.email,e.role,e.active,e.branch_id,e.employee_code,e.created_at,'
        'b.name AS branch_name FROM employees e LEFT JOIN branches b ON b.id=e.branch_id WHERE e.id=%s'
        + (' FOR UPDATE OF e' if lock else ''), (employee_id,)).fetchone()
    allowed = row and (
        actor['role'] == 'MANAGER'
        or (actor['role'] == 'LOCATION_ADMIN' and actor.get('branch_id') is not None
            and row['branch_id'] == actor['branch_id'] and row['role'] == 'EMPLOYEE')
        or actor['id'] == row['id'])
    if not allowed:
        raise HTTPException(404, 'Employee unavailable')
    return row


def joining_profile(conn, employee_id, actor):
    """Designation and joining date from the encrypted joining record; empty if there is none."""
    record = conn.execute("SELECT * FROM joining_records WHERE employee_id=%s AND status='COMPLETE'",
                          (employee_id,)).fetchone()
    if not record:
        return None, {}
    from .joining import view
    try:
        profile = view(conn, record, actor=actor)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Employee joining profile could not be read securely')
    return record, profile


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value)
    return value


# ---------------------------------------------------------------- journey

@router.get('/employees/{employee_id}/timeline')
def timeline(employee_id: UUID, actor=Depends(current_employee)):
    with database() as conn:
        user = live(conn, actor)
        person = scoped_employee(conn, user, employee_id)
        events = []
        draft = conn.execute('SELECT created_at FROM joining_records WHERE employee_id=%s', (employee_id,)).fetchone()
        if draft:
            events.append({'kind': 'JOINING_FORM', 'date': draft['created_at'].date(), 'title': 'Joining form created',
                           'documents': []})
        joined_on = person['created_at'].date()
        if person['role'] == 'EMPLOYEE' and person['employee_code']:
            _, profile = joining_profile(conn, employee_id, user)
            joined_on = _day(profile.get('joining_date')) or joined_on
            events.append({'kind': 'JOINED', 'date': joined_on, 'title': 'Joined',
                           'detail': f"Employee ID {person['employee_code']} issued",
                           'documents': ['Employee ID card']})
        exit_ = conn.execute('SELECT * FROM relievings WHERE employee_id=%s', (employee_id,)).fetchone()
        if exit_:
            numbers = [r['number'] for r in conn.execute(
                'SELECT number FROM generated_documents WHERE employee_id=%s ORDER BY kind DESC', (employee_id,))]
            if exit_['reason'] == 'RESIGNED':
                events.append({'kind': 'RESIGNATION', 'date': exit_['resignation_date'], 'title': 'Resignation',
                               'documents': []})
            events.append({'kind': 'RELIEVED', 'date': exit_['last_working_day'], 'title': 'Relieved',
                           'documents': numbers})
        events.sort(key=lambda e: e['date'])
        status = 'RELIEVED' if exit_ else ('ACTIVE' if person['active'] else 'INACTIVE')
        return {'employee': {'id': person['id'], 'name': person['name'], 'employee_code': person['employee_code'],
                             'branch_name': person['branch_name'], 'status': status},
                'events': events}


# ---------------------------------------------------------------- document vault

@router.get('/employees/{employee_id}/documents')
def documents(employee_id: UUID, category: Category | None = None, actor=Depends(current_employee)):
    with database() as conn:
        user = live(conn, actor)
        person = scoped_employee(conn, user, employee_id)
        admin_view = user['role'] in MANAGEMENT
        items = []

        def add(cat, **item):
            if category is None or category == cat:
                items.append({'category': cat, **item})

        record = conn.execute('SELECT id,status FROM joining_records WHERE employee_id=%s', (employee_id,)).fetchone()
        if record and admin_view:
            # HR records uploaded at joining: Manager / own-branch HR only.
            for doc in conn.execute('SELECT id,kind,mime,byte_size,created_at FROM joining_documents '
                                    'WHERE joining_id=%s ORDER BY created_at,id', (record['id'],)):
                add('JOINING', id=doc['id'], kind=doc['kind'], title=UPLOAD_TITLES.get(doc['kind'], 'Document'),
                    number=None, date=doc['created_at'].date(), source='UPLOADED', mime=doc['mime'],
                    download=f"/api/v1/joining/{record['id']}/documents/{doc['id']}")
            if record['status'] == 'COMPLETE':
                add('EMPLOYMENT', id=record['id'], kind='ID_CARD', title='Employee ID card',
                    number=person['employee_code'], date=person['created_at'].date(), source='AUTO',
                    mime='application/pdf', download=f"/api/v1/joining/{record['id']}/id-card.pdf")

        if user['role'] == 'MANAGER' or user['id'] == person['id']:
            # Salary is Manager-only for administrators; employees see their own Paid payslips.
            for slip in conn.execute("SELECT id,period,paid_at FROM payrolls WHERE employee_id=%s AND status='PAID' "
                                     'ORDER BY period DESC', (employee_id,)):
                add('PAYROLL', id=slip['id'], kind='PAYSLIP', title=f"Payslip {slip['period']:%B %Y}", number=None,
                    date=slip['paid_at'].date(), source='AUTO', mime='application/pdf',
                    download=f"/api/v1/payroll/{slip['id']}/payslip.pdf")

        report_scope, report_args = 'TRUE', ()
        if user['role'] == 'LOCATION_ADMIN':
            report_scope, report_args = 'branch_id=%s', (user['branch_id'],)
        for report in conn.execute(
                f'SELECT id,reference,service_date,resolution_status FROM simple_service_reports '
                f'WHERE employee_id=%s AND {report_scope} ORDER BY submitted_at DESC,id LIMIT %s',
                (employee_id, *report_args, SERVICE_LIMIT)):
            status = 'Resolved' if report['resolution_status'] == 'RESOLVED' else 'Not resolved'
            add('SERVICE', id=report['id'], kind='SERVICE_REPORT', title=f"Service report · {status}",
                number=report['reference'], date=report['service_date'], source='AUTO', mime='application/pdf',
                download=f"/api/v1/service-reports/{report['id']}/pdf")

        for doc in conn.execute('SELECT id,kind,number,issued_on FROM generated_documents WHERE employee_id=%s '
                                'ORDER BY issued_on,kind DESC', (employee_id,)):
            add('EXIT', id=doc['id'], kind=doc['kind'], title=GENERATED_TITLES[doc['kind']], number=doc['number'],
                date=doc['issued_on'], source='AUTO', mime='application/pdf',
                download=f"/api/v2/documents/{doc['id']}/download")

        order = {'EXIT': 0, 'SERVICE': 1, 'PAYROLL': 2, 'EMPLOYMENT': 3, 'JOINING': 4}
        items.sort(key=lambda i: (order[i['category']], -i['date'].toordinal()))
        return {'employee_id': person['id'], 'records': items}


@router.get('/documents/{document_id}/download')
def download(document_id: UUID, actor=Depends(current_employee)):
    with database() as conn:
        user = live(conn, actor)
        doc = conn.execute('SELECT id,employee_id,number,content,sha256 FROM generated_documents WHERE id=%s',
                           (document_id,)).fetchone()
        if not doc:
            raise HTTPException(404, 'Document unavailable')
        scoped_employee(conn, user, doc['employee_id'])
        content = bytes(doc['content'])
        if hashlib.sha256(content).hexdigest() != doc['sha256']:
            raise HTTPException(503, 'Document integrity check failed')
        audit(conn, user['id'], 'GENERATED_DOCUMENT_DOWNLOADED', doc['id'])
    # File name is the document number only; the person's name is printed inside the page.
    return Response(content, media_type='application/pdf',
                    headers={'Content-Disposition': f'attachment; filename="{doc["number"]}.pdf"'})


# ---------------------------------------------------------------- branch letter signatory

class Signatory(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    title: str = Field(min_length=1, max_length=150)


def _branch_signatory(conn, user, branch_id):
    if not (user['role'] == 'MANAGER' or (user['role'] == 'LOCATION_ADMIN' and user.get('branch_id') == branch_id)):
        raise HTTPException(404, 'Branch unavailable')
    row = conn.execute('SELECT id,name,letter_signatory_name,letter_signatory_title FROM branches WHERE id=%s',
                       (branch_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Branch unavailable')
    return {'branch_id': row['id'], 'branch_name': row['name'], 'name': row['letter_signatory_name'],
            'title': row['letter_signatory_title']}


@router.get('/branches/{branch_id}/letter-signatory')
def get_signatory(branch_id: UUID, actor=Depends(current_employee)):
    with database() as conn:
        user = live(conn, actor)
        if user['role'] not in MANAGEMENT:
            raise HTTPException(403, 'Administrator access required')
        return _branch_signatory(conn, user, branch_id)


@router.put('/branches/{branch_id}/letter-signatory')
def set_signatory(branch_id: UUID, body: Signatory, actor=Depends(current_employee)):
    """Who signs relieving letters and experience certificates for this location (Manager only)."""
    with database() as conn:
        user = live(conn, actor)
        if user['role'] != 'MANAGER':
            raise HTTPException(403, 'Only the Manager can set a branch letter signatory')
        _branch_signatory(conn, user, branch_id)
        conn.execute('UPDATE branches SET letter_signatory_name=%s,letter_signatory_title=%s,'
                     'updated_at=clock_timestamp() WHERE id=%s', (body.name, body.title, branch_id))
        audit(conn, user['id'], 'BRANCH_LETTER_SIGNATORY_SET', branch_id)
        return _branch_signatory(conn, user, branch_id)


# ---------------------------------------------------------------- relieving

class Checklist(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id_card_returned: bool
    assets_returned: bool
    handover_completed: bool


class Relieve(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    resignation_date: date
    last_working_day: date
    reason: Literal['RESIGNED', 'CONTRACT_ENDED', 'TERMINATED']
    internal_remarks: str = Field(default='', max_length=2000)
    checklist: Checklist
    final_salary_not_applicable: bool = False


@router.post('/employees/{employee_id}/relieve', status_code=201)
def relieve(employee_id: UUID, body: Relieve, actor=Depends(current_employee)):
    from .simple_reports import clock
    with database() as conn:
        lock_identity(conn)  # Serialized with login/logout so no new session can race the deactivation.
        user = live(conn, actor)
        if user['role'] not in MANAGEMENT:
            raise HTTPException(403, 'Only the Manager or the branch HR/Admin can relieve an employee')
        person = scoped_employee(conn, user, employee_id, lock=True)  # HR/Admin: own branch only (404 otherwise)
        if person['id'] == user['id']:
            raise HTTPException(403, 'You cannot relieve your own account')
        if person['role'] != 'EMPLOYEE' or not person['employee_code']:
            raise HTTPException(409, 'Only employees with a permanent Employee ID can be relieved')
        if conn.execute('SELECT 1 FROM relievings WHERE employee_id=%s', (employee_id,)).fetchone():
            raise HTTPException(409, 'This employee has already been relieved')
        if not person['active']:
            raise HTTPException(409, 'Employee account is inactive; reactivate it before relieving')
        if body.last_working_day < body.resignation_date:
            raise HTTPException(422, 'Last working day must not be before the resignation date')
        stamp, today, _ = clock(conn)
        if body.last_working_day > today:
            raise HTTPException(422, 'Relieve on or after the last working day')
        missing = [name for name, done in body.checklist.model_dump().items() if not done]
        if missing:
            raise HTTPException(422, {'message': 'Complete the clearance checklist first', 'missing': missing})

        last_month = body.last_working_day.replace(day=1)
        unpaid = conn.execute("SELECT period,status FROM payrolls WHERE employee_id=%s AND status<>'PAID' "
                              'AND period<=%s ORDER BY period', (employee_id, last_month)).fetchall()
        if unpaid:
            raise HTTPException(409, {'message': 'Salary must be Paid for every month up to the last working day',
                                      'unpaid': [{'period': str(r['period']), 'status': r['status']} for r in unpaid]})
        final_paid = conn.execute("SELECT 1 FROM payrolls WHERE employee_id=%s AND period=%s AND status='PAID'",
                                  (employee_id, last_month)).fetchone() is not None
        if not final_paid and not body.final_salary_not_applicable:
            raise HTTPException(409, "Mark the final month's salary Paid first, or confirm that salary is not applicable")

        signer = conn.execute('SELECT letter_signatory_name AS name,letter_signatory_title AS title FROM branches '
                              'WHERE id=%s', (person['branch_id'],)).fetchone()
        if not signer or not signer['name'] or not signer['title']:
            raise HTTPException(409, "Set the letter signatory for this employee's branch first (Branches > Letter signatory)")
        signatory = {'name': signer['name'], 'title': signer['title']}

        _, profile = joining_profile(conn, employee_id, user)
        designation = profile.get('designation') or ''
        start = _day(profile.get('joining_date')) or person['created_at'].date()
        if start > body.last_working_day:
            raise HTTPException(409, 'Joining date is after the last working day; correct the joining record first')

        exit_row = conn.execute(
            'INSERT INTO relievings(employee_id,branch_id,resignation_date,last_working_day,reason,conduct,'
            'internal_remarks,checklist,final_salary_status,confirmed_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) '
            'RETURNING *',
            (employee_id, person['branch_id'], body.resignation_date, body.last_working_day, body.reason, 'NOT_STATED',
             body.internal_remarks, Jsonb(body.checklist.model_dump()), 'PAID' if final_paid else 'NOT_APPLICABLE',
             user['id'])).fetchone()

        issued = today
        snapshot_person = {'name': person['name'], 'employee_code': person['employee_code'],
                           'designation': designation, 'branch_name': person['branch_name'] or ''}
        exit_facts = {'resignation_date': body.resignation_date, 'last_working_day': body.last_working_day}
        history = [{'designation': designation, 'branch_name': person['branch_name'] or '', 'start': start,
                    'end': body.last_working_day}]
        created = []
        for kind, code in (('RELIEVING_LETTER', 'RL'), ('EXPERIENCE_LETTER', 'EL')):
            number = conn.execute('SELECT next_document_number(%s,%s) AS n', (code, issued.year)).fetchone()['n']
            token = secrets.token_urlsafe(32)
            try:
                if kind == 'RELIEVING_LETTER':
                    content = letters_pdf.relieving_letter(snapshot_person, exit_facts, number, issued, token, signatory)
                else:
                    content = letters_pdf.experience_certificate(snapshot_person, exit_facts, start, number, issued,
                                                                 token, signatory)
            except Exception:
                raise HTTPException(503, 'Letter generation failed; nothing was changed. Retry.')
            snapshot = {'person': snapshot_person, 'exit': {k: str(v) for k, v in exit_facts.items()}, 'signatory': signatory,
                        'history': [{k: str(v) for k, v in h.items()} for h in history], 'company': company_name()}
            doc = conn.execute(
                'INSERT INTO generated_documents(employee_id,branch_id,kind,number,issued_on,content,sha256,'
                'verify_token,snapshot,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,kind,number,issued_on',
                (employee_id, person['branch_id'], kind, number, issued, content,
                 hashlib.sha256(content).hexdigest(), token, Jsonb(snapshot), user['id'])).fetchone()
            created.append({**doc, 'title': GENERATED_TITLES[kind], 'download': f"/api/v2/documents/{doc['id']}/download"})

        conn.execute('UPDATE employees SET active=false WHERE id=%s', (employee_id,))
        from .face import erase
        erase(conn, employee_id, 'RELIEVED')  # DPDP: biometric data is deleted when the employee leaves
        conn.execute('UPDATE auth_sessions SET revoked_at=clock_timestamp() WHERE employee_id=%s AND revoked_at IS NULL',
                     (employee_id,))
        audit(conn, user['id'], 'EMPLOYEE_RELIEVED', exit_row['id'])
        return {'relieving': {k: exit_row[k] for k in ('id', 'employee_id', 'resignation_date', 'last_working_day',
                                                        'reason', 'final_salary_status', 'confirmed_by', 'created_at')},
                'documents': created}


# ---------------------------------------------------------------- public verification

TOKEN = Path(min_length=32, max_length=64, pattern='^[A-Za-z0-9_-]+$')


@public_router.get('/verify/{token}')
def verify(request: Request, token: str = TOKEN):
    """Public QR target: confirms a letter is genuine. Shows no personal data."""
    with database() as conn:
        row = conn.execute('SELECT kind,number,issued_on FROM generated_documents WHERE verify_token=%s',
                           (token,)).fetchone()
    result = ({'valid': True, 'document_type': GENERATED_TITLES[row['kind']], 'number': row['number'],
               'issued_on': str(row['issued_on']), 'issuer': company_name()} if row else {'valid': False})
    if 'text/html' not in request.headers.get('accept', ''):
        return result if row else Response('{"valid":false}', status_code=404, media_type='application/json')
    if row:
        title, colour = 'Genuine document', '#0F766E'
        lines = (f"<p><b>{escape(result['document_type'])}</b></p><p>Number: {escape(result['number'])}</p>"
                 f"<p>Issued on: {escape(result['issued_on'])}</p><p>Issued by: {escape(result['issuer'])}</p>")
    else:
        title, colour = 'Not found', '#B91C1C'
        lines = '<p>No document matches this code. It may be altered or not issued by this company.</p>'
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{title}</title></head>'
            f'<body style="font-family:system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 20px;color:#0F172A">'
            f'<h1 style="color:{colour};font-size:24px">{title}</h1>{lines}</body></html>')
    return HTMLResponse(page, status_code=200 if row else 404)
