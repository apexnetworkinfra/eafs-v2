"""Default presentation identity only; configured client branding takes precedence."""
import os
from pathlib import Path
APP_NAME='Grazetech Workforce'
COMPANY='Grazetech'
TAGLINE='Your Workforce. Connected.'
def company_name():return os.environ.get('REPORT_COMPANY_NAME',os.environ.get('COMPANY_NAME','')).strip() or APP_NAME
def logo_path():return os.environ.get('REPORT_LOGO_PATH',os.environ.get('COMPANY_LOGO_PATH','')).strip() or str(Path(__file__).resolve().parent/'assets/grazetech-workforce-wordmark.png')
