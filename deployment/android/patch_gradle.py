"""Patch the generated android/app/build.gradle.kts after `flutter create`:
keep the published application id (in.grazetech.*), skip release lint, and sign
every build with the permanent Grazetech key so phones accept updates in place.
The key comes from GitHub Secrets (ANDROID_KEYSTORE_BASE64 + ANDROID_KEY_PASSWORD), decoded
by the workflow to $ANDROID_KEYSTORE_PATH. Without it the build falls back to a temporary key."""
import os
import re
import sys
from pathlib import Path

gradle = Path(sys.argv[1])
app_id = sys.argv[2]
s = gradle.read_text()
s, n = re.subn(r'applicationId = "[^"]+"', f'applicationId = "{app_id}"', s)
assert n == 1, 'applicationId not found'
block = '''android {
    lint {
        checkReleaseBuilds = false
        abortOnError = false
    }
    signingConfigs {
        create("grazetech") {
            storeFile = file(System.getenv("ANDROID_KEYSTORE_PATH"))
            storePassword = System.getenv("ANDROID_KEY_PASSWORD")
            keyAlias = "grazetech"
            keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            storeType = "pkcs12"
        }
    }'''
if not os.environ.get('ANDROID_KEYSTORE_PATH'):
    print('WARNING: no permanent signing key in GitHub Secrets; using a temporary key')
    block = block.split('    signingConfigs {')[0].rstrip()
s = s.replace('android {', block, 1)
# Firebase push needs Android 6.0 (API 23) or newer.
s = re.sub(r'minSdk = flutter\.minSdkVersion', 'minSdk = maxOf(flutter.minSdkVersion, 23)', s)
if os.environ.get('ANDROID_KEYSTORE_PATH'):
  s, n = re.subn(r'signingConfig = signingConfigs\.getByName\("debug"\)', 'signingConfig = signingConfigs.getByName("grazetech")', s)
  assert n == 1, 'release signing line not found'
gradle.write_text(s)
print(s[:1500])
