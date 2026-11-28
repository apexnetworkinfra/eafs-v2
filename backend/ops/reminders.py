"""Sequential Linux reminder loop with a PostgreSQL cross-instance lock.
Each pass: shift reminders and automatic birthday wishes (pushed to phones by the delivery worker)."""
import time,logging
from pathlib import Path
import psycopg
from app.db import database
from app.notifications import reminders
from app.announcements import ensure_birthdays
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')

def once():
    with database() as conn:
        conn.execute("SET LOCAL statement_timeout='60s'")
        if not conn.execute("SELECT pg_try_advisory_xact_lock(4312070) AS acquired").fetchone()['acquired']:return False
        reminders(conn)
        ensure_birthdays(conn)
        # The transaction lock survives until this pass commits/rolls back.
    return True

if __name__=='__main__':
    while True:
        try:once();Path('/tmp/reminders-heartbeat').touch();logging.info('Reminder pass complete')
        except psycopg.Error:logging.error('Reminder pass failed; retrying without credentials or private details in logs')
        except Exception:logging.exception('Reminder pass failed')
        time.sleep(60)
