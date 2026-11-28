"""Write Firebase settings for one app from the GOOGLE_SERVICES_JSON secret (the google-services.json
downloaded from the Firebase console) into android/app/src/main/res/values/firebase.xml.
This is what the google-services Gradle plugin does. Without the secret the app builds without push."""
import json
import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

package = sys.argv[1]
raw = os.environ.get('GOOGLE_SERVICES_JSON', '').strip()
if not raw:
    print('::warning::GOOGLE_SERVICES_JSON secret not set; this APK has no push notifications')
    raise SystemExit(0)
data = json.loads(raw)
client = next((c for c in data['client'] if c['client_info']['android_client_info']['package_name'] == package), None)
if client is None:
    print(f'::warning::google-services.json has no Android app {package}; add it in the Firebase console. No push in this APK.')
    raise SystemExit(0)
info = data['project_info']
values = {
    'google_app_id': client['client_info']['mobilesdk_app_id'],
    'gcm_defaultSenderId': info['project_number'],
    'project_id': info['project_id'],
    'google_api_key': client['api_key'][0]['current_key'],
    'google_crash_reporting_api_key': client['api_key'][0]['current_key'],
}
if info.get('storage_bucket'):
    values['google_storage_bucket'] = info['storage_bucket']
out = Path('android/app/src/main/res/values/firebase.xml')
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n' + ''.join(
    f'    <string name="{k}" translatable="false">{escape(str(v))}</string>\n' for k, v in values.items()) + '</resources>\n')
print(f'Firebase push enabled for {package} (project {info["project_id"]})')
