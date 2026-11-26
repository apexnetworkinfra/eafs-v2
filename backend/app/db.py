import os
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row

@contextmanager
def database():
    conn=psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5)
    try:
        with conn:
            yield conn
    finally:
        # Deferred integrity errors can be raised during commit; close in that case too.
        conn.close()
