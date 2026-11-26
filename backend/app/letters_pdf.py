"""Relieving letter and experience certificate PDFs (A4, company letterhead, QR verification).

Letterhead defaults to the Grazetech company details in branding.py (overridable by
environment). The signatory comes from the employee's branch, set per location by the
Manager; relieving is refused until it is set, so no letter carries a placeholder name.
"""
import io
import os
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .branding import BRANCH_OFFICE, letter_address, letter_company, letter_contact, letter_logo

TEAL = HexColor('#0F766E')
INK = HexColor('#111827')
MUTED = HexColor('#4B5563')
TINT = HexColor('#F0FDFA')
RULE = HexColor('#CBD5E1')
MARGIN = 72  # 0.75 in



def _fonts():
    """Helvetica is built into every PDF reader and has a real bold face.

    The bundled manrope_*.ttf files are one variable font (both report as Manrope-ExtraLight),
    so ReportLab cannot render a true bold from them.
    """


def long_date(value: date) -> str:
    return f'{value.day} {value.strftime("%B %Y")}'


def service_length(start: date, end: date) -> str:
    months = (end.year - start.year) * 12 + end.month - start.month - (1 if end.day < start.day else 0)
    months = max(months, 0)
    years, months = divmod(months, 12)
    parts = []
    if years:
        parts.append(f'{years}\u00a0year' + ('s' if years != 1 else ''))
    if months or not years:
        parts.append(f'{months}\u00a0month' + ('s' if months != 1 else ''))
    return ' '.join(parts)


def _config(name: str, placeholder: str) -> str:
    return os.environ.get(name, '').strip() or placeholder


def verify_url(token: str) -> str:
    base = os.environ.get('PUBLIC_VERIFY_BASE_URL', 'https://api-attendance.grazetech.in/api/v2/verify/').strip()
    return base.rstrip('/') + '/' + token


def _styles():
    _fonts()
    body = ParagraphStyle('LetterBody', fontName='Helvetica', fontSize=11.5, leading=19, textColor=INK, spaceAfter=12)
    return {
        'body': body,
        'title': ParagraphStyle('LetterTitle', parent=body, fontName='Helvetica-Bold', fontSize=16, leading=22,
                                textColor=TEAL, alignment=TA_CENTER, spaceAfter=4),
        'subtitle': ParagraphStyle('LetterSubtitle', parent=body, fontSize=10, leading=14, textColor=MUTED,
                                   alignment=TA_CENTER, spaceAfter=18),
        'small': ParagraphStyle('LetterSmall', parent=body, fontSize=9, leading=13, textColor=MUTED, spaceAfter=0),
        'cell': ParagraphStyle('LetterCell', parent=body, fontSize=10, leading=14, spaceAfter=0),
        'cellhead': ParagraphStyle('LetterCellHead', parent=body, fontName='Helvetica-Bold', fontSize=10,
                                   leading=14, textColor=HexColor('#115E59'), spaceAfter=0),
    }


def _p(text: str, style) -> Paragraph:
    return Paragraph(text, style)


def _letterhead(number: str, issued: date, styles) -> list:
    from reportlab.platypus import Image
    company = escape(letter_company())
    details = [_p(f'<font name="Helvetica-Bold" size="16">{company}</font>', styles['body']),
               _p(escape(letter_address()), styles['small']), _p(escape(letter_contact()), styles['small'])]
    logo_file = letter_logo()
    logo = ''
    if logo_file and Path(logo_file).exists():
        logo = Image(logo_file)
        logo._restrictSize(78, 58)
    right = [_p(f'Ref: <b>{escape(number)}</b>', styles['small']),
             _p(f'Date: <b>{escape(long_date(issued))}</b>', styles['small'])]
    width = A4[0] - 2 * MARGIN
    table = Table([[logo, details, right]], colWidths=[90, width - 90 - 140, 140])
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (1, 0), (1, 0), 10),
                               ('LINEBELOW', (0, 0), (-1, 0), 0.75, RULE), ('BOTTOMPADDING', (0, 0), (-1, -1), 12)]))
    return [table, Spacer(1, 24)]


def _signature(token: str, styles, signatory: dict) -> Table:
    """signatory: {'name', 'title'} of the employee's branch (set per location by the Manager)."""
    name = escape(signatory['name'])
    title = escape(signatory['title'])
    company = escape(letter_company())
    signer = [_p(f'For <b>{company}</b>', styles['body']), Spacer(1, 30),
              _p('______________________________', styles['small']),
              _p(f'<b>{name}</b>', styles['cell']), _p(title, styles['small'])]
    widget = QrCodeWidget(verify_url(token))
    x1, y1, x2, y2 = widget.getBounds()
    size = 78
    drawing = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    drawing.add(widget)
    qr = Table([[drawing], [_p('Scan to verify this document', styles['small'])]], colWidths=[110])
    qr.setStyle(TableStyle([('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                            ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    table = Table([[signer, qr]], colWidths=[A4[0] - 2 * MARGIN - 110, 110])
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'BOTTOM'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    return table


def _page(number: str, issued: date):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(TEAL)
        canvas.rect(0, A4[1] - 10, A4[0], 10, fill=1, stroke=0)
        canvas.setFillColor(TINT)
        canvas.rect(0, 0, A4[0], 48, fill=1, stroke=0)
        canvas.setFillColor(HexColor('#115E59'))
        canvas.setFont('Helvetica', 7.5)
        canvas.drawString(MARGIN, 30, 'Branch Office: ' + BRANCH_OFFICE)
        canvas.drawString(MARGIN, 16, f'System-generated on {long_date(issued)} | Ref {number}')
        canvas.drawRightString(A4[0] - MARGIN, 16, f'Page {doc.page}')
        canvas.restoreState()
    return draw


def _build(story: list, title: str, number: str, issued: date) -> bytes:
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=MARGIN, title=f'{title} {number}', author=letter_company())
    doc.build(story, onFirstPage=_page(number, issued), onLaterPages=_page(number, issued))
    return out.getvalue()


def relieving_letter(person: dict, exit_: dict, number: str, issued: date, token: str, signatory: dict) -> bytes:
    """Fixed standard wording for every employee; only the personal details below change.

    person: name, employee_code, designation. exit_: last_working_day.
    """
    s = _styles()
    name = escape(person['name'])
    designation = escape(person.get('designation') or 'Employee')
    company = escape(letter_company())
    story = _letterhead(number, issued, s)
    story += [
        _p('RELIEVING LETTER', s['title']), Spacer(1, 16),
        _p(f'To,<br/><b>{name}</b><br/>{designation}<br/>Employee ID: {escape(person["employee_code"])}', s['body']),
        _p(f'Dear {name},', s['body']),
        _p(f'This is to certify that you have been relieved from your duties as <b>{designation}</b> with '
           f'<b>{company}</b> with effect from the close of business on '
           f'<b>{escape(long_date(exit_["last_working_day"]))}</b>.', s['body']),
        _p('We confirm that you have completed the handover of your responsibilities and the clearance '
           'formalities of the company.', s['body']),
        _p('We thank you for your services and wish you every success in your future endeavours.', s['body']),
        Spacer(1, 24), _signature(token, s, signatory)]
    return _build(story, 'Relieving Letter', number, issued)


def experience_certificate(person: dict, exit_: dict, start: date, number: str, issued: date, token: str,
                           signatory: dict) -> bytes:
    """Fixed standard wording for every employee; only the personal details below change.

    person: name, employee_code, designation. exit_: last_working_day. start: joining date.
    """
    s = _styles()
    name = escape(person['name'])
    designation = escape(person.get('designation') or 'Employee')
    end = exit_['last_working_day']
    story = _letterhead(number, issued, s)
    story += [
        _p('EXPERIENCE CERTIFICATE', s['title']), _p('To whom it may concern', s['subtitle']),
        _p(f'This is to certify that <b>{name}</b> (Employee ID <b>{escape(person["employee_code"])}</b>) worked with '
           f'<b>{escape(letter_company())}</b> as <b>{designation}</b> from <b>{escape(long_date(start))}</b> to '
           f'<b>{escape(long_date(end))}</b>, a total service of <b>{escape(service_length(start, end))}</b>.', s['body']),
        _p('During this period, their conduct and performance were found to be good.', s['body']),
        _p('We wish them every success in their future career.', s['body']),
        Spacer(1, 24), _signature(token, s, signatory)]
    return _build(story, 'Experience Certificate', number, issued)
