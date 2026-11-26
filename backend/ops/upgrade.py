"""Upgrade an EXISTING production schema to the latest migration, then re-apply runtime grants.

Unlike ops/migrate.py (fresh installs only), this runs against a database that already
holds employees. Each pending migration runs in the same transaction as the grants, so a
failure leaves the schema exactly as it was.

Run only after an encrypted backup, and only with the confirmation flag:
    python -m ops.upgrade --i-have-a-verified-backup
"""
import sys
from pathlib import Path

from app.db import database
from app.migrate import apply_migrations
from ops.migrate import grant_runtime

LATEST = len(list((Path(__file__).resolve().parents[1] / 'migrations').glob('*.sql')))


def main(argv):
    if '--i-have-a-verified-backup' not in argv:
        print('Refused: take an encrypted backup first, then pass --i-have-a-verified-backup.')
        return 2
    with database() as conn:
        conn.execute('SET ROLE workforce_owner')
        conn.execute('SET search_path TO workforce,pg_catalog')
        before = [r['version'] for r in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]
        if not before or before != list(range(1, len(before) + 1)):
            raise RuntimeError(f'Unexpected migration history {before}; refusing to upgrade')
        apply_migrations(conn)
        after = [r['version'] for r in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]
        if after != list(range(1, LATEST + 1)):
            raise RuntimeError(f'Expected migrations 1–{LATEST} after upgrade, found {after}')
        grant_runtime(conn)
    added = after[len(before):]
    print(f'Upgraded schema {before[-1]:03d} -> {after[-1]:03d}; applied {added or "nothing (already current)"}; '
          'runtime grants re-applied.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
