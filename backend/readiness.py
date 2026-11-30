"""Operational readiness: is PostgreSQL reachable and is the schema at the expected revision?

`/health` stays a dependency-free liveness probe. `/health/ready` performs one read-only
query and reports only fixed status words, never URLs, hostnames, credentials or driver errors.
"""

from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from database import DatabaseError, session_scope


@lru_cache(maxsize=1)
def expected_revision() -> str | None:
    """The single Alembic head shipped with this code (read from local files, no database)."""
    config = Config()
    config.set_main_option('script_location', str(Path(__file__).resolve().parent / 'alembic'))
    return ScriptDirectory.from_config(config).get_current_head()


def readiness() -> tuple[bool, dict[str, str]]:
    checks = {'database': 'unavailable', 'schema': 'unknown'}
    try:
        with session_scope() as session:
            current = session.execute(text('SELECT version_num FROM alembic_version')).scalar()
    except DatabaseError:
        return False, checks
    checks['database'] = 'ok'
    checks['schema'] = 'current' if current == expected_revision() else 'migration_required'
    return checks['schema'] == 'current', checks
