from pathlib import Path
from .db import database

def apply_migrations(conn):
    """Same tracked transaction runner, also usable by the controlled owner tool."""
    conn.execute("SELECT pg_advisory_xact_lock(4312041)")
    exists=conn.execute("SELECT to_regclass('schema_migrations') AS name").fetchone()['name']
    applied={r['version'] for r in conn.execute('SELECT version FROM schema_migrations')} if exists else set()
    for path in sorted((Path(__file__).resolve().parents[1]/'migrations').glob('*.sql')):
        version=int(path.name.split('_')[0])
        if version not in applied:
            sql=path.read_text(encoding='utf-8').strip().removeprefix('BEGIN;').removesuffix('COMMIT;')
            conn.execute(sql)
            print(f'Applied migration {version}: {path.name}')

def migrate():
    with database() as conn:apply_migrations(conn)

if __name__=='__main__':migrate()
