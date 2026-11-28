"""Same legacy delivery processor with a non-sensitive health heartbeat.
Also pushes new notifications to phones every 15 seconds (this worker has internet access)."""
import time,logging
from pathlib import Path
import psycopg
from app.delivery import process_once
from app.push import push_once
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
if __name__=='__main__':
    last_push=0.0
    while True:
        try:
            worked=process_once()
            Path('/tmp/delivery-heartbeat').touch()
        except psycopg.Error:
            worked=False;logging.error('Delivery database unavailable; no private exception details logged')
        if time.time()-last_push>=15:
            last_push=time.time()
            try:
                sent=push_once()
                if sent:logging.info('Pushed %s notifications',sent)
            except Exception:logging.error('Push pass failed; will retry')
        if not worked:time.sleep(5)
