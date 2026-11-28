"""Same legacy delivery processor with a non-sensitive health heartbeat.
Also pushes new notifications to phones every 15 seconds (this worker has internet access)
and applies branch transfers whose effective date has come (every minute)."""
import time,logging
from pathlib import Path
import psycopg
from app.delivery import process_once
from app.push import push_once
from app.transfers import apply_due_now
from app.face import run_once as face_pass
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
if __name__=='__main__':
    last_push=0.0
    last_transfer=0.0
    last_face=0.0
    while True:
        try:
            worked=process_once()
            Path('/tmp/delivery-heartbeat').touch()
        except psycopg.Error:
            worked=False;logging.error('Delivery database unavailable; no private exception details logged')
        if time.time()-last_face>=20:
            last_face=time.time()
            try:
                checked=face_pass()
                if checked:logging.info('Face-checked %s punch-ins',checked)
            except Exception:logging.error('Face check pass failed (models installed?); punches are not affected')
        if time.time()-last_transfer>=60:
            last_transfer=time.time()
            try:
                moved=apply_due_now()
                if moved:logging.info('Applied %s branch transfers',moved)
            except Exception:logging.error('Branch transfer pass failed; will retry')
        if time.time()-last_push>=15:
            last_push=time.time()
            try:
                sent=push_once()
                if sent:logging.info('Pushed %s notifications',sent)
            except Exception:logging.error('Push pass failed; will retry')
        if not worked:time.sleep(5)
