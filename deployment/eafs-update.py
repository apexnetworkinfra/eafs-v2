#!/usr/bin/env python3
"""Grazetech Workforce updater for the VPS: fetches builds from the private GitHub repo.

    eafs-update web       Admin website + employee and admin APKs (safe; also run every 10 minutes by a timer)
    eafs-update backend   Backend: backup -> download -> build -> database upgrade -> health check,
                          with automatic rollback of code and image if the health check fails
    eafs-update self      Replace this updater with the latest version from the main branch
    eafs-update status    Show what is installed

Needs a read-only GitHub token in /etc/grazetech-workforce/github-token (root only).
Never prints the token or any secret.
"""
import hashlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = 'apexnetworkinfra/eafs-v2'
API = f'https://api.github.com/repos/{REPO}'
CONF = Path('/etc/grazetech-workforce')
STATE = Path('/var/lib/grazetech-workforce')
ROOT = Path('/opt/apps/grazetech-workforce')
PKG = ROOT / 'grazetech-workforce-vps-package'
WEB = ROOT / 'admin-web'
HEALTH = 'https://api-attendance.grazetech.in/health/ready'
BACKUP_SCRIPT = '/root/grazetech-attendance-backup/backup.sh'
BACKUP_DIR = '/opt/backups/workforce'
BACKUP_KEY = '84D35C732F23BE01C1A81C55257A9FE8D7A59C0A'
COMPOSE = ['docker', 'compose', '--env-file', '.env.production', '-f', 'compose.production.yaml']


def say(msg):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), msg, flush=True)


def fail(msg):
    say('FAILED: ' + msg)
    sys.exit(1)


def token():
    try:
        value = (CONF / 'github-token').read_text().strip()
    except OSError:
        fail(f'GitHub token missing: {CONF / "github-token"} (see deployment/UPDATES.md)')
    if not value:
        fail('GitHub token file is empty')
    return value


def request(url, accept='application/vnd.github+json'):
    req = urllib.request.Request(url, headers={'Authorization': f'Bearer {token()}', 'Accept': accept,
                                               'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'eafs-update'})
    try:
        return urllib.request.urlopen(req, timeout=120)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            fail('GitHub refused the token (expired or no access to the repo). Create a new read-only token.')
        if e.code == 404:
            fail(f'Not found on GitHub: {url}')
        fail(f'GitHub error {e.code} for {url}')
    except urllib.error.URLError as e:
        fail(f'Cannot reach GitHub: {e.reason}')


def release_assets(tag):
    data = json.load(request(f'{API}/releases/tags/{tag}'))
    return {a['name']: a for a in data['assets']}


def download(asset, dest):
    with request(f'{API}/releases/assets/{asset["id"]}', 'application/octet-stream') as res, open(dest, 'wb') as out:
        shutil.copyfileobj(res, out)
    if os.path.getsize(dest) != asset['size']:
        fail(f'Download of {asset["name"]} is incomplete')


def stamp(asset):
    return f'{asset["id"]}:{asset["updated_at"]}:{asset["size"]}'


def read_state(name):
    try:
        return (STATE / name).read_text().strip()
    except OSError:
        return ''


def write_state(name, value):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / name).write_text(value + '\n')


def sync_dir(src: Path, dst: Path, keep=()):
    """Make dst match src in place (dst stays the same folder, so the nginx bind mount keeps working)."""
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(dst.rglob('*'), reverse=True):
        rel = path.relative_to(dst)
        if rel.parts and rel.parts[0] in keep:
            continue
        if not (src / rel).exists():
            path.unlink() if path.is_file() or path.is_symlink() else path.rmdir()
    shutil.copytree(src, dst, dirs_exist_ok=True)
    for path in [dst, *dst.rglob('*')]:
        path.chmod(0o755 if path.is_dir() else 0o644)


# ------------------------------------------------------------------ admin website + APKs

# (release asset, state file, description); each is served from admin-web/download/.
APKS = (
    ('grazetech-workforce.apk', 'employee-apk', 'employee APK'),
    ('grazetech-workforce-admin.apk', 'admin-apk', 'admin APK'),
)
# Small version files the apps read to show "Update available"; published after their APK.
APK_VERSIONS = (
    ('grazetech-workforce.json', 'employee-apk-version'),
    ('grazetech-workforce-admin.json', 'admin-apk-version'),
)

def update_web(quiet=False):
    assets = release_assets('apps-latest')
    web = assets.get('grazetech-workforce-admin-web.zip')
    if not web:
        fail('No admin web build in the apps-latest release')
    changed = False
    with tempfile.TemporaryDirectory() as tmp:
        if stamp(web) != read_state('admin-web'):
            say(f'New admin website build ({web["updated_at"]}); installing')
            zpath = Path(tmp) / 'web.zip'
            download(web, zpath)
            unpacked = Path(tmp) / 'web'
            with zipfile.ZipFile(zpath) as z:
                for name in z.namelist():
                    if name.startswith('/') or '..' in Path(name).parts:
                        fail('Unsafe path in the website zip')
                z.extractall(unpacked)
            if not (unpacked / 'index.html').exists():
                fail('Website zip has no index.html; nothing changed')
            sync_dir(unpacked, WEB, keep=('download',))
            write_state('admin-web', stamp(web))
            changed = True
        for asset_name, state_name, what in APKS:
            apk = assets.get(asset_name)
            if not apk or stamp(apk) == read_state(state_name):
                continue
            say(f'New {what} ({apk["updated_at"]}); publishing')
            target = WEB / 'download'
            target.mkdir(parents=True, exist_ok=True)
            part = target / (asset_name + '.part')
            download(apk, part)
            part.chmod(0o644)
            part.replace(target / asset_name)
            target.chmod(0o755)
            write_state(state_name, stamp(apk))
            changed = True
        for asset_name, state_name in APK_VERSIONS:
            meta = assets.get(asset_name)
            apk_name = asset_name.replace('.json', '.apk')
            apk = assets.get(apk_name)
            # Only advertise a version once its APK is the one being served.
            if not meta or not apk or stamp(meta) == read_state(state_name) or not (WEB / 'download' / apk_name).exists():
                continue
            target = WEB / 'download'
            part = target / (asset_name + '.part')
            download(meta, part)
            part.chmod(0o644)
            part.replace(target / asset_name)
            write_state(state_name, stamp(meta))
            changed = True
    if changed:
        say('Website: https://attendance.grazetech.in')
        say('Employee app: https://attendance.grazetech.in/download/grazetech-workforce.apk')
        say('Admin app:    https://attendance.grazetech.in/download/grazetech-workforce-admin.apk')
    elif not quiet:
        say('Admin website and apps are already up to date')


# ------------------------------------------------------------------ backend

def run(cmd, **kw):
    say('$ ' + ' '.join(cmd))
    return subprocess.run(cmd, cwd=PKG, check=True, **kw)


def env_tag():
    for line in (PKG / '.env.production').read_text().splitlines():
        if line.startswith('APP_IMAGE_TAG='):
            return line.split('=', 1)[1].strip()
    fail('APP_IMAGE_TAG not found in .env.production')


def set_env_tag(tag):
    path = PKG / '.env.production'
    lines = path.read_text().splitlines(keepends=True)
    path.write_text(''.join(f'APP_IMAGE_TAG={tag}\n' if l.startswith('APP_IMAGE_TAG=') else l for l in lines))


def healthy(timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if urllib.request.urlopen(HEALTH, timeout=10).status == 200:
                return True
        except Exception:
            pass
        time.sleep(5)
    return False


def update_backend():
    assets = release_assets('backend-latest')
    bundle, checksum = assets.get('grazetech-workforce-backend.tar.gz'), assets.get('grazetech-workforce-backend.tar.gz.sha256')
    if not bundle or not checksum:
        fail('No backend bundle in the backend-latest release')
    work = Path(tempfile.mkdtemp(prefix='eafs-backend-'))
    download(bundle, work / 'bundle.tar.gz')
    download(checksum, work / 'bundle.sha256')
    expected = (work / 'bundle.sha256').read_text().split()[0]
    if hashlib.sha256((work / 'bundle.tar.gz').read_bytes()).hexdigest() != expected:
        fail('Backend bundle checksum mismatch; nothing changed')
    with tarfile.open(work / 'bundle.tar.gz') as t:
        t.extractall(work / 'x', filter='data')
    commit = (work / 'x' / 'BUILD_COMMIT').read_text().strip()
    if commit == read_state('backend-commit'):
        say(f'Backend {commit} is already installed')
        return
    say(f'Backend update to commit {commit}')
    if (work / 'x' / 'compose.production.yaml').read_bytes() != (PKG / 'compose.production.yaml').read_bytes():
        fail('compose.production.yaml changed in this release; it needs a reviewed manual deployment. Nothing changed.')

    say('Step 1/5: encrypted backup')
    subprocess.run(['bash', BACKUP_SCRIPT, BACKUP_DIR, BACKUP_KEY, f'pre-update to {commit}'], check=True)

    release = ROOT / 'releases' / commit
    if release.exists():
        shutil.rmtree(release)
    shutil.copytree(work / 'x', release)
    old_tag, new_tag = env_tag(), f'git-{commit}'
    rollback_dir = PKG / f'backend.before-{commit}'
    if rollback_dir.exists():
        shutil.rmtree(rollback_dir)
    shutil.copytree(PKG / 'backend', rollback_dir)

    say('Step 2/5: build new version (current version keeps running)')
    shutil.rmtree(PKG / 'backend')
    shutil.copytree(release / 'backend', PKG / 'backend')
    try:
        run(['docker', 'build', '-q', '-t', f'grazetech-workforce-backend:{new_tag}', '-f', 'backend/Dockerfile.production', 'backend'])
    except subprocess.CalledProcessError:
        shutil.rmtree(PKG / 'backend')
        shutil.copytree(rollback_dir, PKG / 'backend')
        fail('Build failed; code restored, live app untouched')

    say('Step 3/5: switch version, upgrade database, start')
    shutil.copy2(PKG / '.env.production', PKG / f'.env.production.before-{commit}')
    set_env_tag(new_tag)
    run(COMPOSE + ['stop', 'api', 'delivery', 'reminders'])
    try:
        run(COMPOSE + ['--profile', 'tools', 'run', '--rm', 'migrate', 'python', '-m', 'ops.upgrade', '--i-have-a-verified-backup'])
    except subprocess.CalledProcessError:
        set_env_tag(old_tag)
        shutil.rmtree(PKG / 'backend')
        shutil.copytree(rollback_dir, PKG / 'backend')
        run(COMPOSE + ['up', '-d', 'api', 'delivery', 'reminders'])
        fail(f'Database upgrade failed (no change was committed); restarted previous version {old_tag}')
    run(COMPOSE + ['up', '-d', 'api', 'delivery', 'reminders'])

    say('Step 4/5: health check')
    if not healthy():
        say(f'Not healthy; rolling back to {old_tag}')
        set_env_tag(old_tag)
        shutil.rmtree(PKG / 'backend')
        shutil.copytree(rollback_dir, PKG / 'backend')
        run(COMPOSE + ['up', '-d', 'api', 'delivery', 'reminders'])
        fail('Rolled back code and image. Any new database tables stay (they are additive). Send the output for review.')

    write_state('backend-commit', commit)
    say(f'Step 5/5: done. Backend {new_tag} is live and healthy (previous: {old_tag}).')
    shutil.rmtree(work, ignore_errors=True)


def update_self():
    with request(f'{API}/contents/deployment/eafs-update.py?ref=main', 'application/vnd.github.raw') as res:
        body = res.read()
    if b'def update_backend' not in body:
        fail('Downloaded updater looks wrong; kept the current one')
    target = Path('/usr/local/bin/eafs-update')
    part = target.with_suffix('.part')
    part.write_bytes(body)
    part.chmod(0o755)
    part.replace(target)
    say('Updater replaced with the latest version from main')


def status():
    print('Backend image tag :', env_tag())
    print('Backend commit    :', read_state('backend-commit') or 'not recorded (installed manually)')
    print('Admin website     :', read_state('admin-web') or 'not recorded')
    print('Employee APK      :', read_state('employee-apk') or 'not published yet')
    print('Admin APK         :', read_state('admin-apk') or 'not published yet')


def main(argv):
    if os.geteuid() != 0:
        fail('Run with sudo')
    command = argv[0] if argv else ''
    if command in ('web', 'backend', 'self'):
        # One update at a time: the 10-minute timer and a manual run must not overlap.
        STATE.mkdir(parents=True, exist_ok=True)
        lock = open(STATE / '.lock', 'w')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if command == 'web' and '--quiet' in argv:
                return 0
            say('Another update is running; waiting for it to finish')
            fcntl.flock(lock, fcntl.LOCK_EX)
    if command == 'web':
        update_web(quiet='--quiet' in argv)
    elif command == 'backend':
        update_backend()
    elif command == 'self':
        update_self()
    elif command == 'status':
        status()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
