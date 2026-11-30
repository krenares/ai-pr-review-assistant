"""Owner-only PostgreSQL backup of the local application database (read-only for the database).

Usage (from the project root):  backend/.venv/bin/python -B scripts/db_backup.py
Uses the backend's own DATABASE_URL validation (local 127.0.0.1:5433 target only). The password is
passed to pg_dump through its environment, never on the command line, and is never printed.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from database import DatabaseError, database_url  # noqa: E402

PG_BIN = Path('/opt/homebrew/opt/postgresql@18/bin')


def main() -> int:
    try:
        url = database_url()
    except DatabaseError as error:
        print(f'FAIL {error}')
        return 1
    for tool in ('pg_dump', 'pg_restore'):
        if not (PG_BIN / tool).exists():
            print(f'FAIL {PG_BIN / tool} not found (brew install postgresql@18).')
            return 1
    target = ROOT / 'backups'
    target.mkdir(mode=0o700, exist_ok=True)
    os.chmod(target, 0o700)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    path = target / f'{url.database}_{stamp}.dump'
    env = {**os.environ, 'PGPASSWORD': url.password or '', 'PGCONNECT_TIMEOUT': '5'}
    base = ['-h', url.host, '-p', str(url.port), '-U', url.username, '--no-password']
    old = os.umask(0o077)
    try:
        dumped = subprocess.run([str(PG_BIN / 'pg_dump'), *base, '-d', url.database, '-Fc', '-f', str(path)],
                                env=env, capture_output=True, text=True, timeout=300)
    finally:
        os.umask(old)
    if dumped.returncode != 0:
        path.unlink(missing_ok=True)
        print('FAIL pg_dump did not complete. Check that PostgreSQL 18 is running: scripts/dev.sh status')
        return 1
    listed = subprocess.run([str(PG_BIN / 'pg_restore'), '--list', str(path)], capture_output=True, text=True, timeout=120)
    entries = [line for line in listed.stdout.splitlines() if line and not line.startswith(';')]
    tables = sum(' TABLE DATA ' in line for line in entries)
    if listed.returncode != 0 or tables == 0:
        print(f'FAIL backup written but could not be listed by pg_restore: {path.relative_to(ROOT)}')
        return 1
    print(f'OK  backup {path.relative_to(ROOT)} ({path.stat().st_size:,} bytes, {tables} table data sections, mode 600)')
    print('    Restore only into a scratch database first; see docs/authentication.md "Prove the backup restores".')
    return 0


if __name__ == '__main__':
    sys.exit(main())
