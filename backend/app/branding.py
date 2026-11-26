"""Default presentation identity only; configured client branding takes precedence."""
import os
from pathlib import Path
APP_NAME='Grazetech Workforce'
COMPANY='Grazetech'
TAGLINE='Your Workforce. Connected.'
def company_name():return os.environ.get('REPORT_COMPANY_NAME',os.environ.get('COMPANY_NAME','')).strip() or APP_NAME
def logo_path():return os.environ.get('REPORT_LOGO_PATH',os.environ.get('COMPANY_LOGO_PATH','')).strip() or str(Path(__file__).resolve().parent/'assets/grazetech-workforce-wordmark.png')

# Company letterhead for issued letters (relieving, experience). Environment variables override.
LETTER_COMPANY = 'Grazetech'
HEAD_OFFICE = ('#69, M.A.C. Complex, Sanniyasi Grammam, Opp. GH & Post Office, '
               'Tirunelveli Junction, Tamil Nadu - 627001, India')
HEAD_OFFICE_CONTACT = '+91 9150759744 · contact@grazetech.in · grazetech.in'
BRANCH_OFFICE = '#861, 3rd Cross, 3rd Main, K N Extension, Mathikere, Yeshwanthpur, Bengaluru - 560022, India'
def letter_company():return os.environ.get('LETTER_COMPANY_NAME','').strip() or LETTER_COMPANY
def letter_address():return os.environ.get('COMPANY_ADDRESS','').strip() or HEAD_OFFICE
def letter_contact():return os.environ.get('LETTER_CONTACT_LINE','').strip() or HEAD_OFFICE_CONTACT
def letter_logo():return os.environ.get('LETTER_LOGO_PATH','').strip() or str(Path(__file__).resolve().parent/'assets/grazetech-logo.png')
