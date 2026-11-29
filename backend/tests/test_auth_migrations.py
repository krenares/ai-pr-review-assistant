"""Isolated end-to-end checks of 0005/0006 and the one-time ownership transfer.

Always runs on a disposable SQLite database. Set AUTH_MIGRATION_TEST_PG_URL to a
*disposable* PostgreSQL database (never the application database) to repeat the same
scenario on PostgreSQL; the test refuses the application's database name.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, Index, MetaData, Table, UniqueConstraint, create_engine, event, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import database
from auth_cli import main as cli_main
from auth_service import AuthError, AuthService
from models import Base

ALEMBIC_INI = Path(__file__).resolve().parents[1] / 'alembic.ini'
HISTORICAL = ('reviews', 'findings', 'reviewed_files', 'static_analysis_runs', 'static_findings', 'static_analyzed_files')
PASSWORD = 'synthetic-Admin-passphrase-42'


def sqlite_engine():
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    event.listen(engine, 'connect', lambda connection, _: connection.execute('PRAGMA foreign_keys=ON'))
    return engine


def create_pre_auth_schema(engine):
    """SQLite cannot replay 0002's constraint ALTER, so build the exact 0004 schema from the
    current models minus every ownership column/index, then stamp it as 0004."""
    metadata = MetaData(naming_convention=Base.metadata.naming_convention)
    for name in HISTORICAL:
        source = Base.metadata.tables[name]
        columns = [column._copy() for column in source.columns if column.name != 'user_id']
        constraints = [CheckConstraint(c.sqltext.text, name=c.name) for c in source.constraints if isinstance(c, CheckConstraint)]
        constraints += [UniqueConstraint(*[col.name for col in c.columns], name=c.name) for c in source.constraints
                        if isinstance(c, UniqueConstraint) and 'user_id' not in [col.name for col in c.columns]]
        table = Table(name, metadata, *columns, *constraints)
        for index in source.indexes:
            if 'user_id' not in [column.name for column in index.columns]:
                Index(index.name, *[table.c[column.name] for column in index.columns], unique=index.unique)
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)'))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0004_review_model_selection')"))


class MigrationScenario:
    """Runs Alembic against the supplied engine with the production target guard bypassed."""

    def __init__(self, test, engine):
        self.test, self.engine = test, engine
        for target, value in (('database.get_engine', lambda: engine), ('database.verify_database_target', lambda connection: None)):
            patcher = patch(target, value)
            patcher.start()
            test.addCleanup(patcher.stop)
        self.config = Config(str(ALEMBIC_INI))

    def upgrade(self, revision):
        command.upgrade(self.config, revision)

    def downgrade(self, revision):
        command.downgrade(self.config, revision)

    def revision(self):
        with self.engine.connect() as connection:
            return connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one()

    def table(self, name):
        return Table(name, MetaData(), autoload_with=self.engine)

    def seed_history(self, reviews=15, runs=5):
        """Synthetic stand-ins for the 15 reviews and 5 static runs, with child rows."""
        tables = {name: Base.metadata.tables[name] for name in HISTORICAL}
        now = datetime(2026, 11, 20, tzinfo=timezone.utc)
        with self.engine.begin() as connection:
            for index in range(reviews):
                review_id = uuid4()
                connection.execute(tables['reviews'].insert().values(
                    id=review_id, pr_url=f'https://github.com/example/project/pull/{index + 1}', repository_owner='example',
                    repository_name='project', pr_number=index + 1, provider=('OpenAI', 'Anthropic', 'Gemini')[index % 3],
                    model_identifier='synthetic-model', summary=f'Synthetic summary {index}', status='completed',
                    input_tokens=10 + index, output_tokens=5, files_analyzed=1, diff_characters_analyzed=100,
                    is_partial=index % 4 == 0, created_at=now + timedelta(minutes=index)))
                for finding in range(index % 3):
                    connection.execute(tables['findings'].insert().values(
                        id=uuid4(), review_id=review_id, file_path='app.py', severity='High', category='Bug',
                        title=f'Finding {finding}', explanation='Synthetic.', recommendation='Synthetic.', line_number=finding + 1))
                connection.execute(tables['reviewed_files'].insert().values(id=uuid4(), review_id=review_id, file_path='app.py', analyzed=True))
            for index in range(runs):
                run_id, sha = uuid4(), f'{index:040x}'
                connection.execute(tables['static_analysis_runs'].insert().values(
                    id=run_id, pr_url='https://github.com/example/project/pull/1', repository_owner='example',
                    repository_name='project', pr_number=1, head_repository='example/project', head_sha=sha, base_sha=sha,
                    baseline_sha=sha, baseline_status='available', engine='Semgrep CE', engine_version='synthetic',
                    rules_version='synthetic', rules_sha256='a' * 64, status='completed', duration_ms=10,
                    created_at=now + timedelta(hours=index), changed_files=1, files_not_retrieved=0, warnings=[],
                    disclaimer='Synthetic.'))
                connection.execute(tables['static_findings'].insert().values(
                    id=uuid4(), run_id=run_id, revision_side='head', analysis_revision=sha, rule_id='synthetic.rule',
                    file_path='app.py', start_line=1, end_line=1, start_column=1, end_column=2, original_severity='WARNING',
                    normalized_severity='Medium', message='Synthetic.', coverage_status='complete_file', attribution='not_assessed'))
                connection.execute(tables['static_analyzed_files'].insert().values(
                    id=uuid4(), run_id=run_id, file_path='app.py', change_status='modified', language='Python',
                    revision_side='head', analysis_revision=sha, status='analyzed'))

    def fingerprint(self):
        """Row counts plus a content hash of every historical column except ownership."""
        result = {}
        with self.engine.connect() as connection:
            for name in HISTORICAL:
                table = self.table(name)
                columns = [c for c in table.c if c.name != 'user_id']
                rows = connection.execute(select(*columns).order_by(table.c.id)).all()
                result[name] = (len(rows), hashlib.sha256(repr([tuple(map(str, row)) for row in rows]).encode()).hexdigest())
        return result

    def owners(self, table):
        with self.engine.connect() as connection:
            return connection.execute(text(f'SELECT user_id FROM {table}')).scalars().all()

    def service(self):
        factory = sessionmaker(bind=self.engine, expire_on_commit=False)

        @contextmanager
        def sessions():
            with factory() as session:
                yield session
        return AuthService(sessions=sessions, verify_target=lambda connection: None)


class OwnershipTransferChecks:
    """Shared scenario; subclasses supply a disposable engine."""

    def make_engine(self):
        raise NotImplementedError

    def setUp(self):
        self.engine = self.make_engine()
        self.scenario = MigrationScenario(self, self.engine)
        if self.engine.dialect.name == 'sqlite':
            create_pre_auth_schema(self.engine)
        else:
            self.scenario.upgrade('0004_review_model_selection')  # Replays the real 0001-0004 chain.
        self.scenario.seed_history()
        self.before = self.scenario.fingerprint()

    def test_full_cutover_preserves_every_historical_row_and_assigns_only_ownership(self):
        s = self.scenario
        s.upgrade('0005_auth_and_ownership')
        self.assertEqual(s.fingerprint(), self.before)
        self.assertEqual(set(s.owners('reviews')), {None})
        self.assertEqual(len(s.owners('static_analysis_runs')), 5)
        # 0006 refuses while anything is unassigned and leaves the schema at 0005.
        with self.assertRaises(RuntimeError):
            s.upgrade('0006_require_ownership')
        self.assertEqual(s.revision(), '0005_auth_and_ownership')

        service = s.service()
        with self.assertRaises(AuthError) as mismatch:
            service.bootstrap_admin('admin@example.com', 'Admin', PASSWORD, expect_reviews=14, expect_static_runs=5)
        self.assertIn('Nothing was changed', mismatch.exception.message)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT count(*) FROM users')).scalar_one(), 0)
        self.assertEqual(set(s.owners('reviews')), {None})

        result = service.bootstrap_admin('Admin@Example.com', 'Admin', PASSWORD, expect_reviews=15, expect_static_runs=5)
        self.assertEqual((result.reviews, result.static_runs), (15, 5))
        for table in ('reviews', 'static_analysis_runs'):
            self.assertEqual({str(owner).replace('-', '') for owner in s.owners(table)}, {result.admin_id.hex})
        self.assertEqual(s.fingerprint(), self.before)
        with self.engine.connect() as connection:
            row = connection.execute(text('SELECT email, role, status, password_hash FROM users')).one()
        self.assertEqual(row[:3], ('admin@example.com', 'admin', 'active'))
        self.assertTrue(row[3].startswith('$argon2id$') and PASSWORD not in row[3])
        with self.assertRaises(AuthError):
            service.bootstrap_admin('second@example.com', 'Second', PASSWORD, expect_reviews=0, expect_static_runs=0)

        s.upgrade('0006_require_ownership')
        self.assertEqual(s.revision(), '0006_require_ownership')
        self.assertFalse(next(c for c in inspect(self.engine).get_columns('reviews') if c['name'] == 'user_id')['nullable'])
        reviews = Base.metadata.tables['reviews']  # Typed columns; ownership deliberately omitted.
        with self.assertRaises(IntegrityError), self.engine.begin() as connection:
            connection.execute(reviews.insert().values(
                id=uuid4(), pr_url='https://github.com/example/project/pull/99', repository_owner='example', repository_name='project',
                pr_number=99, provider='OpenAI', model_identifier='m', summary='s', status='completed',
                files_analyzed=0, diff_characters_analyzed=0, is_partial=False))
        self.assertEqual(s.fingerprint(), self.before)
        # Bootstrap after cutover is refused rather than reassigning anything.
        with self.assertRaises(AuthError):
            service.bootstrap_admin('late@example.com', 'Late', PASSWORD, expect_reviews=0, expect_static_runs=0)
        login = service.login('admin@example.com', PASSWORD, '127.0.0.1')
        self.assertEqual(login.principal.user.role, 'admin')

    def test_downgrades_keep_every_review_and_scan(self):
        s = self.scenario
        s.upgrade('0005_auth_and_ownership')
        s.service().bootstrap_admin('admin@example.com', 'Admin', PASSWORD, expect_reviews=15, expect_static_runs=5)
        s.upgrade('0006_require_ownership')
        s.downgrade('0005_auth_and_ownership')
        s.downgrade('0004_review_model_selection')
        self.assertEqual(s.fingerprint(), self.before)
        self.assertNotIn('users', inspect(self.engine).get_table_names())
        self.assertNotIn('user_id', [c['name'] for c in inspect(self.engine).get_columns('reviews')])

    def test_bootstrap_requires_the_transfer_revision(self):
        with self.assertRaises(Exception):
            self.scenario.service().bootstrap_admin('admin@example.com', 'Admin', PASSWORD, expect_reviews=15, expect_static_runs=5)
        self.assertEqual(self.scenario.fingerprint(), self.before)

    def test_cli_bootstrap_is_interactive_confirmed_and_reports_counts_only(self):
        s = self.scenario
        s.upgrade('0005_auth_and_ownership')
        output = []
        answers = iter(['admin@example.com', 'Admin', 'TRANSFER'])
        code = cli_main(['bootstrap-admin', '--expect-reviews', '15', '--expect-static-runs', '5'], service=s.service(),
                        ask=lambda prompt: next(answers), read_secret=lambda prompt: PASSWORD,
                        interactive=lambda: True, out=output.append)
        self.assertEqual(code, 0)
        joined = '\n'.join(output)
        self.assertIn('Transferred 15 reviews and 5 static runs', joined)
        self.assertNotIn(PASSWORD, joined)
        self.assertNotIn('$argon2', joined)
        status = []
        self.assertEqual(cli_main(['status'], service=s.service(), out=status.append), 0)
        self.assertIn('unowned_reviews: 0', status)
        self.assertIn('unowned_static_runs: 0', status)

    def test_cli_refuses_non_interactive_input_and_unconfirmed_transfer(self):
        s = self.scenario
        s.upgrade('0005_auth_and_ownership')
        output = []
        self.assertEqual(cli_main(['bootstrap-admin', '--expect-reviews', '15', '--expect-static-runs', '5'],
                                  service=s.service(), interactive=lambda: False, out=output.append), 2)
        answers = iter(['admin@example.com', 'Admin', 'no'])
        self.assertEqual(cli_main(['bootstrap-admin', '--expect-reviews', '15', '--expect-static-runs', '5'],
                                  service=s.service(), ask=lambda prompt: next(answers), read_secret=lambda prompt: PASSWORD,
                                  interactive=lambda: True, out=output.append), 1)
        mismatched = iter([PASSWORD, PASSWORD + 'x'])
        answers = iter(['admin@example.com', 'Admin'])
        self.assertEqual(cli_main(['bootstrap-admin', '--expect-reviews', '15', '--expect-static-runs', '5'],
                                  service=s.service(), ask=lambda prompt: next(answers), read_secret=lambda prompt: next(mismatched),
                                  interactive=lambda: True, out=output.append), 1)
        self.assertEqual(set(s.owners('reviews')), {None})
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT count(*) FROM users')).scalar_one(), 0)


class SQLiteOwnershipTransferTests(OwnershipTransferChecks, unittest.TestCase):
    def make_engine(self):
        engine = sqlite_engine()
        self.addCleanup(engine.dispose)
        return engine


@unittest.skipUnless(os.environ.get('AUTH_MIGRATION_TEST_PG_URL'), 'Set AUTH_MIGRATION_TEST_PG_URL to a disposable PostgreSQL database.')
class PostgreSQLOwnershipTransferTests(OwnershipTransferChecks, unittest.TestCase):
    def make_engine(self):
        engine = create_engine(os.environ['AUTH_MIGRATION_TEST_PG_URL'], hide_parameters=True)
        with engine.connect() as connection:
            name, port = connection.execute(text('SELECT current_database(), inet_server_port()')).one()
        if name == 'pr_review_assistant' or port == 5433:
            raise unittest.SkipTest('Refusing to run destructive migration checks against the application database.')
        with engine.begin() as connection:
            connection.execute(text('DROP SCHEMA public CASCADE'))
            connection.execute(text('CREATE SCHEMA public'))
        self.addCleanup(engine.dispose)
        return engine


if __name__ == '__main__':
    unittest.main()
