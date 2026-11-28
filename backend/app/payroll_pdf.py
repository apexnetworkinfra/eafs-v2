from .branding import company_name,logo_path
"""Private payslip rendering; bytes are frozen by the Paid transaction."""
import io,os
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Image
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

def payslip(row):
    for name,file in [('PayrollManrope','manrope_regular.ttf'),('PayrollManropeBold','manrope_bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(Path(__file__).resolve().parent/'fonts'/file)))
    navy=colors.HexColor('#142D4E');teal=colors.HexColor('#00558C');body=ParagraphStyle('PayrollBody',fontName='PayrollManrope',fontSize=9,leading=14,textColor=navy,spaceAfter=6,wordWrap='CJK');title=ParagraphStyle('PayrollTitle',parent=body,fontName='PayrollManropeBold',fontSize=20,leading=26,spaceAfter=14)
    p=lambda value:Paragraph(escape(str(value)),body)
    output=io.BytesIO();doc=SimpleDocTemplate(output,pagesize=A4,leftMargin=40,rightMargin=40,topMargin=42,bottomMargin=48);story=[]
    logo=logo_path()
    if logo:
        image=Image(logo);image._restrictSize(130,55);story.append(image)
    story.extend([Paragraph(escape(company_name() or 'Grazetech Workforce'),title),Paragraph('Salary Payslip | INR',title)])
    snapshot=row['snapshot'];employee=snapshot['employee'];story.extend([p('Employee: '+employee['name']),p('Employee ID: '+str(employee.get('employee_code') or 'Not configured')),p('Branch: '+str(employee.get('branch_name') or employee.get('branch_id') or 'Not configured')),p('Payroll month: '+str(row['period'])[:7]),p('Paid: '+str(row['paid_at']))])
    def table(items,widths=(285,220)):
        t=Table([[p(k),p(v)] for k,v in items],colWidths=widths,repeatRows=1,hAlign='LEFT');t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E7F4F4')),('LINEBELOW',(0,0),(-1,0),0.7,teal),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),5)]));story.append(t);story.append(Spacer(1,12))
    table([('Salary breakdown','INR / count'),*[(k.replace('_',' ').title(),v) for k,v in snapshot['summary'].items()],('Calculated earnings',row['earnings']),*([('Expense reimbursement',snapshot['reimbursement_total'])] if snapshot.get('reimbursements') else []),('Net adjustments',row['adjustments']),('Final paid amount',row['final_amount'])])
    if snapshot.get('reimbursements'):
        names={'TRAVEL':'Travel','FUEL':'Fuel','FOOD':'Food','LODGING':'Lodging','PARTS':'Parts','OTHER':'Other'}
        table([('Expense claim (approved)','INR'),*[(str(c['date'])+' — '+names.get(c['category'],c['category']),c['amount']) for c in snapshot['reimbursements']]])
    unique_rates=sorted({(d['rate'],d['date']) for d in snapshot['days']});story.append(p('Daily rates and policy snapshots are listed by payroll date below. Holiday takes precedence over Weekly Off; approved CL/SL/EL is paid, LOP (Loss of Pay) is unpaid.'))
    table([('Adjustment / reason','Amount'),*[(a['kind']+' — '+a['reason'],a['amount']) for a in row.get('adjustment_history',[])]])
    entries=[('Date / state / daily rate','Payable hours / earnings / policy')]
    for day in snapshot['days']:
        policy=day.get('policy');policy_text=('Weekly '+('Paid' if policy['weekly_off_paid'] else 'Unpaid')+'; Holiday '+('Paid' if policy['holiday_paid'] else 'Unpaid')+'; effective '+str(policy['effective_from'])) if policy else 'No off-day policy needed/configured'
        entries.append((day['date']+' | '+day.get('branch_name','')+' | '+day['state']+' | INR '+str(day['rate']),day['payable_hours']+' h | INR '+str(day['earnings'])+' | '+policy_text))
    table(entries)
    def footer(canvas,document):
        canvas.setFont('PayrollManrope',8);canvas.setFillColor(navy);canvas.drawString(40,25,'Confidential salary information');canvas.drawRightString(A4[0]-40,25,'Page '+str(document.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer);return output.getvalue()


def payroll_report(rows,period):
    output=io.BytesIO();doc=SimpleDocTemplate(output,pagesize=A4,leftMargin=40,rightMargin=40,topMargin=40,bottomMargin=40)
    style=ParagraphStyle('MonthlyPayrollReport',fontName='Helvetica',fontSize=9,leading=13,wordWrap='CJK')
    p=lambda v:Paragraph(escape(str(v)),style)
    data=[[p(v) for v in ('Employee / ID','Month / status','Earnings / adjustments','Final INR')]]
    for row in rows:
        emp=row['snapshot']['employee'];data.append([p(emp['name']+' / '+str(emp.get('employee_code') or 'Not configured')),p(str(row['period'])[:7]+' / '+row['status']),p(str(row['earnings'])+' / '+str(row['adjustments'])),p(row['final_amount'] if row['final_amount'] is not None else 'Requires review')])
    table=Table(data,colWidths=[160,105,140,100],repeatRows=1);table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E7F4F4')),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    def footer(canvas,document):canvas.setFont('Helvetica',8);canvas.drawString(40,24,'Confidential | Payroll report | Page '+str(document.page))
    doc.build([p('Grazetech Workforce | Payroll report | '+str(period)[:7]),Spacer(1,15),table],onFirstPage=footer,onLaterPages=footer);return output.getvalue()
