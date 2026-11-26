from .branding import company_name,logo_path
"""Reuse bundled Manrope/ReportLab for safe, wrapping report records."""
import io,os
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

def render(kind,columns,rows,start,end):
    for name,file in [('FinalManrope','manrope_regular.ttf'),('FinalManropeBold','manrope_bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(Path(__file__).resolve().parent/'fonts'/file)))
    body=ParagraphStyle('FinalBody',fontName='FinalManrope',fontSize=9,leading=14,spaceAfter=5,wordWrap='CJK',textColor=HexColor('#142D4E'))
    title=ParagraphStyle('FinalTitle',parent=body,fontName='FinalManropeBold',fontSize=18,leading=25,spaceAfter=14)
    heading=ParagraphStyle('FinalHeading',parent=body,fontName='FinalManropeBold',fontSize=11,leading=16,spaceBefore=12,spaceAfter=7,keepWithNext=True,textColor=HexColor('#00558C'))
    out=io.BytesIO();doc=SimpleDocTemplate(out,pagesize=A4,leftMargin=42,rightMargin=42,topMargin=42,bottomMargin=45)
    story=[Paragraph(escape(company_name() or 'Grazetech Workforce'),title),Paragraph(escape(kind.title()+' Report'),title),Paragraph(escape(f'{start} to {end} | {len(rows)} records | Confidential'),body)]
    if not rows:story.append(Paragraph('No authorized records match these filters.',body))
    for index,row in enumerate(rows,1):
        story.append(Paragraph('Record '+str(index),heading))
        for key in columns:story.append(Paragraph(escape(key.replace('_',' ').title())+': '+escape(str(row.get(key) if row.get(key) is not None else 'Not recorded')).replace('\n','<br/>'),body))
        story.append(Spacer(1,8))
    def footer(canvas,document):canvas.setFont('FinalManrope',8);canvas.drawString(42,24,'Grazetech Workforce | Confidential');canvas.drawRightString(A4[0]-42,24,'Page '+str(document.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer);return out.getvalue()
