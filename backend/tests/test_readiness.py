"""Readiness probe and production API-docs toggle. Disposable SQLite only; no network."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

import main
from database import DatabaseError
from readiness import expected_revision

BACKEND = Path(__file__).resolve().parents[1]


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as connection:
            connection.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)'))
        patcher = patch('database.get_engine', lambda: self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(main.app)

    def stamp(self, revision):
        with self.engine.begin() as connection:
            connection.execute(text('DELETE FROM alembic_version'))
            connection.execute(text('INSERT INTO alembic_version VALUES (:r)'), {'r': revision})

    def test_expected_revision_is_the_single_shipped_head(self):
        heads = sorted(p.name.split('_')[0] for p in (BACKEND / 'alembic' / 'versions').glob('0*.py'))
        self.assertTrue(expected_revision().startswith(heads[-1]))

    def test_ready_when_database_reachable_and_schema_current(self):
        self.stamp(expected_revision())
        response = self.client.get('/health/ready')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ready', 'checks': {'database': 'ok', 'schema': 'current'}})
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_pending_migration_is_not_ready(self):
        self.stamp('0007_developer_quotas')
        response = self.client.get('/health/ready')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['checks'], {'database': 'ok', 'schema': 'migration_required'})

    def test_unreachable_database_reports_only_fixed_words(self):
        def fail():
            raise DatabaseError('postgresql://user:secret@host/db')  # Must never be echoed.
        with patch('database.get_engine', fail):
            response = self.client.get('/health/ready')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'not_ready', 'checks': {'database': 'unavailable', 'schema': 'unknown'}})
        self.assertNotIn('secret', response.text)

    def test_liveness_needs_no_database(self):
        with patch('database.get_engine', side_effect=AssertionError('liveness touched the database')):
            self.assertEqual(self.client.get('/health').json(), {'status': 'ok'})


class ApiDocsToggleTests(unittest.TestCase):
    def probe(self, value):
        env = {**os.environ, 'PYTHON_DOTENV_DISABLED': '1'}
        env.pop('API_DOCS_ENABLED', None)
        if value is not None:
            env['API_DOCS_ENABLED'] = value
        code = ('from fastapi.testclient import TestClient; import main; c = TestClient(main.app); '
                'print(c.get("/docs").status_code, c.get("/openapi.json").status_code, c.get("/redoc").status_code)')
        return subprocess.run([sys.executable, '-B', '-c', code], cwd=BACKEND, env=env, capture_output=True,
                              text=True, check=True, timeout=60).stdout.split()

    def test_docs_on_by_default_and_off_in_production(self):
        self.assertEqual(self.probe(None), ['200', '200', '200'])
        self.assertEqual(self.probe('false'), ['404', '404', '404'])


class SecurityHeaderTests(unittest.TestCase):
    def test_baseline_headers_present_and_route_values_preserved(self):
        client = TestClient(main.app)
        health = client.get('/health')
        self.assertEqual(health.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(health.headers['x-frame-options'], 'DENY')
        self.assertEqual(health.headers['referrer-policy'], 'same-origin')
        def offline():
            raise DatabaseError('offline')  # Never reach a real database from this test.
        with patch('database.get_engine', offline):
            callback = client.get('/api/github/oauth/callback', params={'state': 'x' * 30, 'code': 'c'}, follow_redirects=False)
        self.assertEqual(callback.headers['referrer-policy'], 'no-referrer')  # Route-specific value wins.
        self.assertEqual(callback.headers['x-frame-options'], 'DENY')


if __name__ == '__main__':
    unittest.main()
