"""Same legacy delivery processor with a non-sensitive health heartbeat."""
import time,logging
from pathlib import Path
import psycopg
from app.delivery import process_once
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
if __name__=='__main__':
    while True:
        try:
            worked=process_once()
            Path('/tmp/delivery-heartbeat').touch()
        except psycopg.Error:
            worked=False;logging.error('Delivery database unavailable; no private exception details logged')
        if not worked:time.sleep(5)
