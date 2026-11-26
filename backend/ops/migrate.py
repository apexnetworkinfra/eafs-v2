"""Fresh production schema only. No imported data, sample users or bootstrap."""
from app.db import database
from pathlib import Path
from app.migrate import apply_migrations

LATEST=len(list((Path(__file__).resolve().parents[1]/'migrations').glob('*.sql')))

def grant_runtime(conn,schema='workforce',runtime='workforce_runtime'):
    from psycopg import sql
    s=sql.Identifier(schema);r=sql.Identifier(runtime)
    conn.execute(sql.SQL('REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM PUBLIC').format(s))
    conn.execute(sql.SQL('REVOKE ALL ON ALL SEQUENCES IN SCHEMA {} FROM PUBLIC').format(s))
    conn.execute(sql.SQL('REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA {} FROM PUBLIC').format(s))
    conn.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(s,r))
    conn.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA {} TO {}').format(s,r))
    conn.execute(sql.SQL('REVOKE INSERT,UPDATE ON {}.schema_migrations FROM {}').format(s,r))
    conn.execute(sql.SQL('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}').format(s,r))
    conn.execute(sql.SQL('GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {} TO {}').format(s,r))

if __name__=='__main__':
    with database() as conn:
        conn.execute('SET ROLE workforce_owner');conn.execute('SET search_path TO workforce,pg_catalog')
        present=conn.execute("SELECT to_regclass('employees') AS t").fetchone()['t']
        if present and conn.execute('SELECT count(*) AS n FROM employees').fetchone()['n']:
            raise RuntimeError('Fresh initialization refused: employee records already exist. Use a separately reviewed upgrade procedure.')
        apply_migrations(conn)
        versions=[row['version'] for row in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]
        if versions!=list(range(1,LATEST+1)):raise RuntimeError(f'Expected migrations 001–{LATEST:03d} only')
        grant_runtime(conn)
    print(f'Fresh schema 001–{LATEST:03d} initialized; runtime grants applied. No employee accounts created.')
