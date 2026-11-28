from .branding import company_name,logo_path
"""Customer-facing PDF from an approved immutable snapshot; no invented company details."""
import io
import os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.utils import ImageReader
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,Image,KeepTogether
from reportlab.lib.pagesizes import A4

NAVY=colors.HexColor('#102D49');TEAL=colors.HexColor('#00558C')

def generate_direct_summary(employee,reports,start,end,query,generated):
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='DirectBody',fontSize=10,leading=15,textColor=NAVY,spaceAfter=8,wordWrap='CJK'))
    styles.add(ParagraphStyle(name='DirectSection',parent=styles['Heading2'],textColor=TEAL,spaceBefore=14,keepWithNext=True))
    def text(value):return Paragraph(escape(str(value or '')).replace('\n','<br/>'),styles['DirectBody'])
    story=[Paragraph('Employee Service Reports',styles['Title']),text('Direct employee submissions - no task approval required.'),
        text('Employee: '+employee['name']),text('Employee ID: '+str(employee['id'])),
        text('Hospital / branch: '+(employee.get('home_branch') or 'Unassigned')),
        text(f"Service dates: {start or 'All dates'} to {end or 'All dates'} (Asia/Kolkata)"),
        text('Generated (UTC): '+generated.isoformat(timespec='seconds')),text('Search filter: '+(query or 'None')),text(f'Reports: {len(reports)}')]
    if not reports:story.append(text('No direct service reports match these filters.'))
    for row in reports:
        story.append(Paragraph(escape(str(row['service_date'])+' | '+row['customer_site']),styles['DirectSection']))
        story.extend([text('Report ID: '+str(row['id'])),text('Submitted employee: '+row['employee_name']),text('Service address: '+row['service_address']),
            text('Submitted (server time): '+row['submitted_at'].isoformat(timespec='seconds')),text('Work description: '+row['work_description'])])
    def footer(canvas,doc):
        canvas.setStrokeColor(TEAL);canvas.line(42,35,A4[0]-42,35)
        canvas.setFillColor(NAVY);canvas.setFont('Helvetica',8);canvas.drawString(42,23,'Grazetech Workforce | Employee Service Reports')
        canvas.drawRightString(A4[0]-42,23,f'Page {doc.page}')
    out=io.BytesIO();SimpleDocTemplate(out,pagesize=A4,leftMargin=50,rightMargin=50,topMargin=40,bottomMargin=48,
        title='Employee Service Reports').build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()

def generate_employee_summary(employee,calls,start,end,generated):
    """Live admin summary; never an approval or customer-delivery artifact."""
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='EmployeeBody',fontName='Helvetica',fontSize=10,leading=14,textColor=NAVY,spaceAfter=7,wordWrap='CJK'))
    styles.add(ParagraphStyle(name='EmployeeSection',parent=styles['Heading2'],textColor=TEAL,spaceBefore=14,keepWithNext=True))
    def text(value):return Paragraph(escape(str(value if value is not None else 'Not recorded')).replace('\n','<br/>'),styles['EmployeeBody'])
    def stamp(value):return value.isoformat(sep=' ',timespec='seconds') if isinstance(value,datetime) else str(value or 'Not recorded')
    story=[Paragraph('Employee Service Summary',styles['Title']),
        text('Administrative summary - not an approved final service report.'),
        text('Employee: '+employee['name']),text('Employee ID: '+str(employee['id'])),
        text('Assigned hospital / branch: '+(employee.get('home_branch') or 'Unassigned')),
        text('Generated (UTC): '+stamp(generated)),
        text(f"Service assignment date range: {start or 'All dates'} to {end or 'All dates'}"),
        text('Includes every matching service ever assigned to this employee, including ended assignments. Status is current; participation and work history are retained in full for matching services.'),
        text(f'Services: {len(calls)}')]
    if not calls:story.append(text('No services assigned for the selected date range.'))
    for call in calls:
        story.append(Paragraph(escape(call['call_number']+' | '+call['hospital_site']),styles['EmployeeSection']))
        story.extend([text('Status: '+call['status']+' | Priority: '+call['priority']),text('Description: '+call['issue']),
            text(f"Service assignment date: {call['assignment_date']} | Due: {call.get('due_date') or 'Not set'}"),
            text('Created (server time): '+stamp(call['created_at']))])
        for member in call['participation']:
            role='Lead engineer' if member['responsibility']=='LEAD' else 'Supporting engineer'
            story.extend([text(role+' | '+('Historical assignment' if member['ended_at'] else 'Current assignment')),
                text(f"Assigned: {stamp(member['assigned_at'])} | Accepted: {stamp(member['accepted_at']) if member['accepted_at'] else 'Not accepted'} | Ended: {stamp(member['ended_at']) if member['ended_at'] else 'Still assigned'}")])
        story.append(text('Work actually performed by this employee:'))
        if not call['employee_work']:story.append(text('No work updates recorded by this employee.'))
        for work in call['employee_work']:
            story.extend([text(stamp(work['created_at'])+' | '+work['responsibility']),text('Work: '+work['work_performed']),
                text('Findings: '+work['findings']),text('Remarks: '+work['remarks'])])
            if work.get('on_hold_reason'):story.extend([text('On Hold reason: '+work['on_hold_reason']),text('Pending issue: '+(work.get('pending_issues') or ''))])
    def footer(canvas,doc):
        canvas.setStrokeColor(TEAL);canvas.line(42,35,A4[0]-42,35)
        canvas.setFont('Helvetica',8);canvas.setFillColor(NAVY)
        canvas.drawString(42,23,'Employee Service Summary | Administrative use')
        canvas.drawRightString(A4[0]-42,23,f'Page {doc.page}')
    out=io.BytesIO()
    SimpleDocTemplate(out,pagesize=A4,leftMargin=50,rightMargin=50,topMargin=40,bottomMargin=48,
        title='Employee Service Summary').build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()

def generate_pdf(snapshot,review,version,submitted_at,photos):
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='BodyReport',fontName='Helvetica',fontSize=10,leading=15,textColor=NAVY,spaceAfter=8,wordWrap='CJK'))
    styles.add(ParagraphStyle(name='SectionReport',parent=styles['Heading2'],textColor=TEAL,spaceBefore=15,spaceAfter=8))
    def text(value):return Paragraph(escape(str(value or '')).replace('\n','<br/>'),styles['BodyReport'])
    def stamp(value):
        if not value:return 'Not accepted'
        return datetime.fromisoformat(str(value)).strftime('%d %b %Y %H:%M:%S %z')
    def section(title):story.append(Paragraph(escape(title),styles['SectionReport']))
    story=[];out=io.BytesIO();call=snapshot['call']
    company=company_name()
    logo=logo_path()
    if logo:
        image=Image(logo);image._restrictSize(130,55);story.append(image)
    if company:story.append(Paragraph(escape(company),styles['Title']))
    story.append(Paragraph('SERVICE REPORT',ParagraphStyle(name='titleReport',parent=styles['Title'],alignment=TA_LEFT,textColor=NAVY)))
    story.append(text(f"{call['call_number']}  |  Version {version}  |  APPROVED"))
    fields=[('Hospital / Site',call['hospital_site']),('Customer',call['customer_name']),('Customer email',call['customer_email']),
            ('Assignment date',call['assignment_date']),('Submitted (server time)',stamp(submitted_at)),('Lead engineer',snapshot['lead']['name'])]
    table=Table([[text(k),text(v)] for k,v in fields],colWidths=[140,355],hAlign='LEFT')
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),colors.HexColor('#E8F3F3')),('VALIGN',(0,0),(-1,-1),'TOP'),
                              ('LINEBELOW',(0,0),(-1,-1),0.3,colors.HexColor('#D4E1E5')),('LEFTPADDING',(0,0),(-1,-1),9)]))
    story.append(table)
    for title,value in [('Original reported issue',call['issue']),('Work performed',snapshot['work_performed']),
                        ('Current findings',snapshot['findings']),('Resolution — '+snapshot['resolution_status'],snapshot['resolution']),('Remarks',snapshot['remarks'])]:
        section(title);story.append(text(value or '—'))
    section('Participating engineers and service history')
    for member in snapshot['engineers']:
        story.append(text(f"{member['name']} | {member['responsibility']} | Assigned {stamp(member['assigned_at'])} | Accepted {stamp(member.get('accepted_at'))}"))
    for work in snapshot['work_history']:
        block=[text(f"{work['engineer_name']} | {work['responsibility']} | {stamp(work['created_at'])}"),text('Work: '+work['work_performed']),
               text('Findings: '+work['findings']),text('Remarks: '+work['remarks'])]
        if work.get('on_hold_reason'):block.append(text('On Hold: '+work['on_hold_reason']+' | Pending: '+(work.get('pending_issues') or '')))
        story.append(KeepTogether(block))
    if photos:
        section('Service photos')
        for index,path in enumerate(photos,1):
            image=Image(str(path));image._restrictSize(420,260)
            story.append(KeepTogether([text(f'Service photo {index}'),image,Spacer(1,10)]))
    section('Approval')
    story.append(text(f"Approved by {review['reviewer_name']} | {stamp(review['reviewed_at'])} (server time)"))
    story.append(text('Approval remarks: '+(review['remarks'] or '—')))
    def footer(canvas,doc):
        canvas.setStrokeColor(TEAL);canvas.line(42,35,A4[0]-42,35)
        canvas.setFont('Helvetica',8);canvas.setFillColor(NAVY)
        canvas.drawString(42,23,call['call_number']+' | Approved service report')
        canvas.drawRightString(A4[0]-42,23,f'Page {doc.page}')
    SimpleDocTemplate(out,pagesize=A4,rightMargin=50,leftMargin=50,topMargin=40,bottomMargin=48,
                      title=call['call_number']+' Service Report',author=company).build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()


def generate_simple_service_pdf(reports,generated,start=None,end=None,single=False,filter_label='All authorized reports'):
    """Immutable Module 7 snapshots. No assignment, approval or customer delivery."""
    if single and reports and reports[0].get('form_version')==2:return generate_universal_service_pdf(reports[0],generated)
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    fonts=Path(__file__).resolve().parent/'fonts'
    for name,file in [('EAFSManrope','manrope_regular.ttf'),('EAFSManropeBold','manrope_bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(fonts/file)))
    styles=getSampleStyleSheet()
    body=ParagraphStyle('SimpleBody',fontName='EAFSManrope',fontSize=9,leading=14,textColor=NAVY,spaceAfter=7,wordWrap='CJK')
    heading=ParagraphStyle('SimpleHeading',fontName='EAFSManropeBold',fontSize=12,leading=17,textColor=TEAL,spaceBefore=13,spaceAfter=6,keepWithNext=True)
    title=ParagraphStyle('SimpleTitle',fontName='EAFSManropeBold',fontSize=21,leading=27,textColor=NAVY,spaceAfter=14)
    def text(value):return Paragraph(escape(str(value if value is not None and value!='' else 'Not recorded')).replace('\n','<br/>'),body)
    story=[];company=company_name();logo=logo_path()
    if logo:
        image=Image(logo);image._restrictSize(140,50);story.extend([image,Spacer(1,10)])
    story.extend([text(company),Paragraph('Service Report' if single else 'Employee Service Summary',title),text('Employee-submitted service report' if single else 'Chronological employee service report summary'),text('Generated: '+generated.isoformat(timespec='seconds'))])
    if not single:
        latest=reports[-1] if reports else {};resolved=sum(r['resolution_status']=='RESOLVED' for r in reports)
        story.extend([text('Employee: '+latest.get('employee_name','Not recorded')),text('Employee ID: '+(latest.get('employee_code') or 'Not assigned')),text('Historical branches: '+', '.join(sorted({r['branch_name'] for r in reports}))),text(f'Date range: {start or "All dates"} to {end or "All dates"}'),text(filter_label),text(f'Total reports: {len(reports)} | Resolved: {resolved} | Not Resolved: {len(reports)-resolved}')])
    if single and reports:
        # v2: the service engineer is named prominently inside the page (never in the file name).
        row=reports[0];label=ParagraphStyle('EngineerLabel',parent=body,fontName='Helvetica-Bold',fontSize=8,leading=11,textColor=TEAL,spaceAfter=2)
        name=ParagraphStyle('EngineerName',parent=body,fontName='Helvetica-Bold',fontSize=15,leading=19,spaceAfter=4)
        cell=lambda v:Paragraph(escape(str(v)),body)
        panel=Table([[Paragraph('SERVICE ENGINEER',label)],[Paragraph(escape(row['employee_name']),name)],
            [Table([[cell('Employee ID: '+(row['employee_code'] or 'Not assigned')),cell('Branch: '+row['branch_name'])],
                    [cell('Mobile: '+(row['mobile'] or 'Not recorded')),cell('Email: '+row['email'])]],colWidths=[230,230])]],colWidths=[470])
        panel.setStyle(TableStyle([('BOX',(0,0),(-1,-1),1.2,colors.HexColor('#99F6E4')),('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#F0FDFA')),
            ('LEFTPADDING',(0,0),(-1,-1),12),('RIGHTPADDING',(0,0),(-1,-1),12),('TOPPADDING',(0,0),(0,0),10),('BOTTOMPADDING',(0,-1),(-1,-1),10)]))
        story.extend([Spacer(1,6),panel,Spacer(1,8)])
    for row in reports:
        story.append(Paragraph(escape(row['reference'])+' | '+('Resolved' if row['resolution_status']=='RESOLVED' else 'Not Resolved'),heading))
        story.extend([text('Submitted: '+row['submitted_at'].isoformat(timespec='seconds')+' | Date timezone: '+row['organization_timezone']),text('Employee: '+row['employee_name']+' | Employee ID: '+(row['employee_code'] or 'Not assigned')),text('Mobile: '+(row['mobile'] or 'Not recorded')+' | Email: '+row['email']),text('Branch at submission: '+row['branch_name'])])
        for label,key in [('Issue','issue'),('Resolution Provided','resolution'),('Next Visit','next_visit')]:story.extend([Paragraph(label,heading),text(row[key] or ('Not specified' if key=='next_visit' else 'Not recorded'))])
    def footer(canvas,doc):
        canvas.setStrokeColor(TEAL);canvas.line(44,37,A4[0]-44,37);canvas.setFillColor(NAVY);canvas.setFont('EAFSManrope',8);canvas.drawString(44,24,'Service Management | Confidential');canvas.drawRightString(A4[0]-44,24,f'Page {doc.page}')
    out=io.BytesIO();SimpleDocTemplate(out,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=40,bottomMargin=54,title='Service Report' if single else 'Employee Service Summary',author=company).build(story,onFirstPage=footer,onLaterPages=footer);return out.getvalue()


CALL_TYPES={'INSTALLATION':'Installation','BREAKDOWN':'Breakdown / Repair','PREVENTIVE':'Preventive maintenance','SERVICE':'Service visit','INSPECTION':'Inspection','OTHER':'Other'}

def generate_universal_service_pdf(row,generated):
    """Service report v2: universal one-page field-service format (always fits on one A4 page).
    The customer signs the printed copy; the engineer scans and uploads it."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import KeepInFrame
    fonts=Path(__file__).resolve().parent/'fonts'
    for name,file in [('EAFSManrope','manrope_regular.ttf'),('EAFSManropeBold','manrope_bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(fonts/file)))
    d=row.get('details') or {}
    INK=colors.HexColor('#0F1F33');MUTED=colors.HexColor('#5B6B7F');LINE=colors.HexColor('#CBD5E1');SOFT=colors.HexColor('#F1F5F9');BRAND=colors.HexColor('#1E3A8A')
    st=lambda n,**k:ParagraphStyle(n,fontName=k.pop('font','EAFSManrope'),textColor=k.pop('color',INK),**k)
    label=st('L',font='EAFSManropeBold',fontSize=7,leading=9,color=MUTED)
    value=st('V',fontSize=9,leading=12)
    strong=st('S',font='EAFSManropeBold',fontSize=10.5,leading=13)
    head=st('H',font='EAFSManropeBold',fontSize=8,leading=10,color=colors.white)
    big=st('B',font='EAFSManropeBold',fontSize=18,leading=22,color=BRAND)
    small=st('Sm',fontSize=7.5,leading=10,color=MUTED)
    def p(v,style=value,empty='—'):return Paragraph(escape(str(v)).replace('\n','<br/>') if v not in (None,'') else empty,style)
    def field(name,v,style=value):return [Paragraph(name.upper(),label),p(v,style)]
    W=A4[0]-72
    company=company_name();logo=logo_path()
    stamp=row['submitted_at'].astimezone(ZoneInfo(row.get('organization_timezone') or 'Asia/Kolkata'))
    left=[]
    if logo:
        img=Image(logo);img._restrictSize(150,46);img.hAlign='LEFT';left.append(img)
    left+= [Paragraph(escape(company),strong),p(row.get('branch_address') or row.get('branch_name'),small)]
    right=[Paragraph('SERVICE REPORT',big),Paragraph('Report No. <b>'+escape(row['reference'])+'</b>',value),Paragraph('Date: '+stamp.strftime('%d %b %Y'),value)]
    header=Table([[left,right]],colWidths=[W*0.58,W*0.42])
    header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('ALIGN',(1,0),(1,0),'RIGHT'),('LINEBELOW',(0,0),(-1,0),2,BRAND),('BOTTOMPADDING',(0,0),(-1,-1),8),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    for para in right:para.style=ParagraphStyle('R'+para.style.name,parent=para.style,alignment=2)
    def box(title,rows,width):
        t=Table([[Paragraph(title,head)]]+[[r] for r in rows],colWidths=[width])
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),BRAND),('BOX',(0,0),(-1,-1),0.8,LINE),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,1),(-1,-1),3),('BOTTOMPADDING',(0,-1),(-1,-1),6)]))
        return t
    half=(W-10)/2
    def pair(a,b,w):
        t=Table([[a,b]],colWidths=[w/2-4,w/2-4]);t.setStyle(TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('VALIGN',(0,0),(-1,-1),'TOP')]));return t
    engineer=box('SERVICE ENGINEER',[field('Name',row['employee_name'],strong),pair(field('Employee ID',row.get('employee_code') or 'Not assigned'),field('Mobile',row.get('mobile')),half-16),field('Email',row.get('email')),field('Branch',row.get('branch_name'))],half)
    customer=box('CUSTOMER',[field('Customer / Company',d.get('customer_name'),strong),pair(field('Contact person',d.get('contact_person')),field('Phone',d.get('customer_phone')),half-16),field('Site address',d.get('site_address'))],half)
    people=Table([[engineer,customer]],colWidths=[half+5,half+5]);people.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(0,0),5),('RIGHTPADDING',(1,0),(1,0),0)]))
    status='Completed' if row['resolution_status']=='RESOLVED' else 'Pending'
    grid=[[field('Call / Ticket No.',d.get('call_number')),field('Call type',CALL_TYPES.get(d.get('call_type'),'Service visit')),field('Time in',d.get('time_in')),field('Time out',d.get('time_out')),field('Status',status,strong)],
          [field('Equipment / Product',d.get('equipment')),field('Model',d.get('model')),field('Serial No.',d.get('serial_number')),'','']]
    call=Table(grid,colWidths=[W*0.26,W*0.22,W*0.17,W*0.17,W*0.18])
    call.setStyle(TableStyle([('BOX',(0,0),(-1,-1),0.8,LINE),('INNERGRID',(0,0),(-1,-1),0.5,LINE),('SPAN',(2,1),(4,1)),('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,-1),SOFT),('LEFTPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    def section(title,text):
        t=Table([[Paragraph(title,head)],[p(text)]],colWidths=[W])
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),BRAND),('BOX',(0,0),(-1,-1),0.8,LINE),('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,1),(-1,1),5),('BOTTOMPADDING',(0,1),(-1,1),7)]))
        return t
    def sign(title,lines):
        rows=[[Paragraph(title,head)],[Spacer(1,46)],[Table([[Paragraph(x.upper(),label)] for x in lines],colWidths=[half-16])]]
        t=Table(rows,colWidths=[half]);t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),BRAND),('BOX',(0,0),(-1,-1),0.8,LINE),('LINEABOVE',(0,2),(-1,2),0.6,LINE),('LEFTPADDING',(0,0),(-1,-1),8)]))
        return t
    signs=Table([[sign('ENGINEER SIGNATURE',['Name: '+row['employee_name'],'Date:']),sign('CUSTOMER SIGNATURE & SEAL',['Name:','Date:'])]],colWidths=[half+5,half+5])
    signs.setStyle(TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(0,0),5),('RIGHTPADDING',(1,0),(1,0),0)]))
    body=[header,Spacer(1,10),people,Spacer(1,8),call,Spacer(1,8),section('PROBLEM REPORTED',row['issue']),Spacer(1,6),section('WORK DONE / RESOLUTION',row['resolution'])]
    if d.get('parts_used'):body+=[Spacer(1,6),section('PARTS / MATERIALS USED',d['parts_used'])]
    if row.get('next_visit'):body+=[Spacer(1,6),section('RECOMMENDATION / NEXT VISIT',row['next_visit'])]
    if d.get('customer_remarks'):body+=[Spacer(1,6),section('CUSTOMER REMARKS',d['customer_remarks'])]
    body+=[Spacer(1,10),Paragraph('I confirm the above work was carried out to my satisfaction.',small),Spacer(1,4),signs]
    def footer(canvas,doc):
        canvas.setFont('EAFSManrope',7);canvas.setFillColor(MUTED)
        canvas.drawString(36,22,f"{row['reference']}  ·  Submitted {stamp.strftime('%d %b %Y %H:%M')}  ·  Computer-generated report; customer signs the printed copy.")
        canvas.drawRightString(A4[0]-36,22,company)
    out=io.BytesIO()
    doc=SimpleDocTemplate(out,pagesize=A4,leftMargin=36,rightMargin=36,topMargin=30,bottomMargin=36,title='Service Report '+row['reference'],author=company)
    frame_h=A4[1]-30-36
    doc.build([KeepInFrame(W,frame_h-4,body,mode='shrink')],onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()
