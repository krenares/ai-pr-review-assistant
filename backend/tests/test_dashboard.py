"""Dashboard SELECT-only aggregates on synthetic isolated SQLite; no live services."""
from datetime import timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from sqlalchemy import event, text
from sqlalchemy.orm import Session

import main
from dashboard_service import DashboardService, get_dashboard_service
from database import DatabaseError
from test_review_persistence import storage_fixture
from test_review_comparison import seed, WHEN
from test_static_persistence import scan_result
from static_persistence_service import StaticPersistenceService
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user


class DashboardTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine, _ = storage_fixture(self)
        self.service = Owned(DashboardService())
        main.app.dependency_overrides[get_dashboard_service] = lambda: self.service
        self.addCleanup(main.app.dependency_overrides.clear)
        sign_in(self)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test')
        self.addAsyncCleanup(self.client.aclose)

    async def test_empty_database_has_real_zero_totals_and_stable_provider_slots(self):
        response = await self.client.get('/api/dashboard')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['scope'], 'saved_ai_reviews')
        self.assertEqual(data['total_saved_reviews'], 0)
        self.assertEqual(data['total_saved_ai_findings'], 0)
        self.assertEqual(data['reviews_by_provider'], [
            {'provider': 'OpenAI', 'saved_reviews': 0}, {'provider': 'Anthropic', 'saved_reviews': 0},
            {'provider': 'Gemini', 'saved_reviews': 0}])
        self.assertEqual(data['recent_reviews'], [])
        self.assertEqual(data['recent_limit'], 5)

    async def test_multiple_findings_do_not_inflate_reviews_and_legacy_claude_is_canonical(self):
        seed(self.engine, identifier=1, findings=('High', 'Medium', 'Low'))
        seed(self.engine, identifier=2, provider='Claude', findings=('Low',))
        seed(self.engine, identifier=3, provider='Anthropic', findings=())
        seed(self.engine, identifier=4, provider='Gemini', findings=('High', 'Medium'))
        data = (await self.client.get('/api/dashboard')).json()
        self.assertEqual(data['total_saved_reviews'], 4)
        self.assertEqual(data['total_saved_ai_findings'], 6)
        self.assertEqual([item['saved_reviews'] for item in data['reviews_by_provider']], [1, 2, 1])
        self.assertEqual(sum(item['finding_count'] for item in data['recent_reviews']), 6)
        self.assertIn('Claude', [item['provider'] for item in data['recent_reviews']])

    async def test_totals_cover_entire_database_not_only_recent_page(self):
        for i in range(1, 9):
            seed(self.engine, identifier=i, owner='Different' if i % 2 else 'Example', number=i,
                findings=('High',) if i % 2 else (), created_at=WHEN + timedelta(minutes=i))
        data = (await self.client.get('/api/dashboard')).json()
        self.assertEqual(data['total_saved_reviews'], 8)
        self.assertEqual(data['total_saved_ai_findings'], 4)
        self.assertEqual([UUID(item['id']).int for item in data['recent_reviews']], [8, 7, 6, 5, 4])
        self.assertEqual([item['finding_count'] for item in data['recent_reviews']], [0, 1, 0, 1, 0])

    async def test_recent_timestamp_ties_have_deterministic_uuid_order(self):
        for i in [2, 1, 3]: seed(self.engine, identifier=i, created_at=WHEN)
        data = (await self.client.get('/api/dashboard')).json()
        self.assertEqual([UUID(item['id']).int for item in data['recent_reviews']], [3, 2, 1])

    async def test_all_saved_statuses_count_as_runs_without_inventing_model_access(self):
        for i, status in enumerate(['completed', 'pending', 'failed'], 1):
            seed(self.engine, identifier=i, status=status, model='historical-model')
        data = (await self.client.get('/api/dashboard')).json()
        self.assertEqual(data['total_saved_reviews'], 3)
        self.assertEqual(data['total_saved_ai_findings'], 0)
        self.assertEqual({row['status'] for row in data['recent_reviews']}, {'completed', 'pending', 'failed'})
        self.assertTrue(all(row['model_identifier'] == 'historical-model' for row in data['recent_reviews']))
        self.assertTrue(all(row['requested_model_identifier'] is None for row in data['recent_reviews']))
        self.assertNotIn('available_models', data)

    async def test_static_analysis_findings_are_excluded(self):
        Owned(StaticPersistenceService()).save('https://github.com/example/synthetic/pull/1', scan_result())
        seed(self.engine, identifier=1, findings=('High',))
        data = (await self.client.get('/api/dashboard')).json()
        self.assertEqual(data['total_saved_reviews'], 1)
        self.assertEqual(data['total_saved_ai_findings'], 1)
        self.assertNotIn('static_analysis', data)

    async def test_endpoint_executes_only_selects_and_never_calls_upstreams_or_writes(self):
        seed(self.engine, identifier=1, findings=('Medium',))
        statements = []
        def record(connection, cursor, statement, parameters, context, executemany): statements.append(statement)
        event.listen(self.engine, 'before_cursor_execute', record)
        self.addCleanup(event.remove, self.engine, 'before_cursor_execute', record)
        with patch('main.GitHubService.fetch', new_callable=AsyncMock) as github, \
             patch('main.OpenAIReviewService.analyze', new_callable=AsyncMock) as openai, \
             patch('main.ClaudeReviewService.analyze', new_callable=AsyncMock) as claude, \
             patch('main.GeminiReviewService.analyze', new_callable=AsyncMock) as gemini, \
             patch('main.get_static_service', side_effect=AssertionError('No scanning')), \
             patch('model_catalog.ModelCatalog.discover', new_callable=AsyncMock) as discovery:
            response = await self.client.get('/api/dashboard')
        self.assertEqual(response.status_code, 200)
        for upstream in [github, openai, claude, gemini, discovery]: upstream.assert_not_awaited()
        self.assertTrue(statements)
        self.assertTrue(all(statement.lstrip().upper().startswith('SELECT') for statement in statements))
        with Session(self.engine) as session:
            self.assertEqual(session.execute(text('SELECT COUNT(*) FROM reviews')).scalar_one(), 1)
            self.assertEqual(session.execute(text('SELECT COUNT(*) FROM findings')).scalar_one(), 1)

    async def test_database_errors_have_no_fake_zeros_or_private_diagnostics(self):
        with patch.object(self.service, 'summary', side_effect=DatabaseError('private-connection-diagnostic')):
            response = await self.client.get('/api/dashboard')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-connection-diagnostic', response.text)
        self.assertNotIn('total_saved_reviews', response.json())

    async def test_missing_schema_is_sanitized(self):
        with self.engine.begin() as connection: connection.execute(text('DROP TABLE findings'))
        response = await self.client.get('/api/dashboard')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('no such table', response.text)
        self.assertNotIn('SELECT', response.text)

    async def test_dashboard_is_get_only(self):
        response = await self.client.post('/api/dashboard', json={})
        self.assertEqual(response.status_code, 405)
