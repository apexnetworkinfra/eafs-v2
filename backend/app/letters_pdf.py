"""Relieving letter and experience certificate PDFs (A4, company letterhead, QR verification).

Company details come from configuration only (COMPANY_NAME, COMPANY_ADDRESS,
COMPANY_LOGO_PATH, LETTER_SIGNATORY_NAME, LETTER_SIGNATORY_TITLE). Nothing is invented:
missing values print as a visible placeholder so an unconfigured letter is never mistaken
for a finished one.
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

from .branding import company_name, logo_path

TEAL = HexColor('#0F766E')
INK = HexColor('#111827')
MUTED = HexColor('#4B5563')
TINT = HexColor('#F0FDFA')
RULE = HexColor('#CBD5E1')
MARGIN = 72  # 0.75 in

REASON_TEXT = {
    'RESIGNED': 'following acceptance of {his_her} resignation dated {resignation}',
    'CONTRACT_ENDED': 'on completion of {his_her} contract',
    'TERMINATED': 'as per the decision of the management',
}
CONDUCT_TEXT = {'GOOD': 'good', 'SATISFACTORY': 'satisfactory'}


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
    company = escape(company_name())
    address = escape(_config('COMPANY_ADDRESS', '[Company address not configured]'))
    left = [_p(f'<font name="Helvetica-Bold" size="15">{company}</font>', styles['body']),
            _p(address, styles['small'])]
    right = [_p(f'Ref: <b>{escape(number)}</b>', styles['small']),
             _p(f'Date: <b>{escape(long_date(issued))}</b>', styles['small'])]
    table = Table([[left, right]], colWidths=[A4[0] - 2 * MARGIN - 170, 170])
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ALIGN', (1, 0), (1, 0), 'RIGHT'),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                               ('LINEBELOW', (0, 0), (-1, 0), 0.75, RULE), ('BOTTOMPADDING', (0, 0), (-1, -1), 14)]))
    return [table, Spacer(1, 26)]


def _signature(token: str, styles) -> Table:
    name = escape(_config('LETTER_SIGNATORY_NAME', '[Signatory name not configured]'))
    title = escape(_config('LETTER_SIGNATORY_TITLE', 'Authorised Signatory'))
    company = escape(company_name())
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
    logo = logo_path()

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(TEAL)
        canvas.rect(0, A4[1] - 10, A4[0], 10, fill=1, stroke=0)
        if logo and Path(logo).exists():
            try:
                canvas.drawImage(logo, A4[0] - MARGIN - 110, A4[1] - 52, 110, 32, preserveAspectRatio=True,
                                 anchor='ne', mask='auto')
            except (OSError, ValueError):
                pass
        canvas.setFillColor(TINT)
        canvas.rect(0, 0, A4[0], 40, fill=1, stroke=0)
        canvas.setFillColor(HexColor('#115E59'))
        canvas.setFont('Helvetica', 8)
        canvas.drawString(MARGIN, 16, f'System-generated on {long_date(issued)} | Ref {number}')
        canvas.drawRightString(A4[0] - MARGIN, 16, f'Page {doc.page}')
        canvas.restoreState()
    return draw


def _build(story: list, title: str, number: str, issued: date) -> bytes:
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=MARGIN, title=f'{title} {number}', author=company_name())
    doc.build(story, onFirstPage=_page(number, issued), onLaterPages=_page(number, issued))
    return out.getvalue()


def relieving_letter(person: dict, exit_: dict, number: str, issued: date, token: str) -> bytes:
    """person: name, employee_code, designation, branch_name. exit_: resignation_date, last_working_day, reason."""
    s = _styles()
    his_her = 'their'
    name = escape(person['name'])
    reason = REASON_TEXT[exit_['reason']].format(his_her=his_her, resignation=escape(long_date(exit_['resignation_date'])))
    designation = escape(person.get('designation') or 'Employee')
    story = _letterhead(number, issued, s)
    story += [
        _p('RELIEVING LETTER', s['title']), Spacer(1, 16),
        _p(f'To,<br/><b>{name}</b><br/>Employee ID: {escape(person["employee_code"])}', s['body']),
        _p(f'Dear {name},', s['body']),
        _p(f'This is to confirm that you are relieved from your duties as <b>{designation}</b> at our '
           f'<b>{escape(person["branch_name"])}</b> branch with effect from the close of business on '
           f'<b>{escape(long_date(exit_["last_working_day"]))}</b>, {reason}.', s['body']),
        _p('We confirm that you have completed the handover of your responsibilities and the clearance '
           'formalities recorded by the company, and that your final salary has been settled.', s['body']),
        _p('We thank you for your contribution to the organisation and wish you success in your future endeavours.',
           s['body']),
        Spacer(1, 24), _signature(token, s)]
    return _build(story, 'Relieving Letter', number, issued)


def experience_certificate(person: dict, exit_: dict, history: list, number: str, issued: date, token: str) -> bytes:
    """history: list of {designation, branch_name, start, end} in date order (one row today; transfers add rows)."""
    s = _styles()
    name = escape(person['name'])
    start = history[0]['start']
    end = exit_['last_working_day']
    story = _letterhead(number, issued, s)
    story += [
        _p('EXPERIENCE CERTIFICATE', s['title']), _p('To whom it may concern', s['subtitle']),
        _p(f'This is to certify that <b>{name}</b> (Employee ID <b>{escape(person["employee_code"])}</b>) was employed '
           f'with <b>{escape(company_name())}</b> from <b>{escape(long_date(start))}</b> to '
           f'<b>{escape(long_date(end))}</b>, a total service of <b>{escape(service_length(start, end))}</b>.', s['body'])]
    rows = [[_p('Designation', s['cellhead']), _p('Branch', s['cellhead']), _p('From', s['cellhead']), _p('To', s['cellhead'])]]
    for item in history:
        rows.append([_p(escape(item.get('designation') or 'Employee'), s['cell']), _p(escape(item['branch_name']), s['cell']),
                     _p(escape(long_date(item['start'])), s['cell']), _p(escape(long_date(item['end'])), s['cell'])])
    table = Table(rows, colWidths=[150, 120, 90, 91], repeatRows=1)
    table.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 1, RULE), ('BACKGROUND', (0, 0), (-1, 0), TINT),
                               ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 7),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
    story += [table, Spacer(1, 16)]
    conduct = CONDUCT_TEXT.get(exit_['conduct'])
    if conduct:
        story.append(_p(f'During this period, {name}\'s conduct was <b>{conduct}</b>.', s['body']))
    story += [_p('This certificate is issued on request. We wish them every success in their career.', s['body']),
              Spacer(1, 24), _signature(token, s)]
    return _build(story, 'Experience Certificate', number, issued)
