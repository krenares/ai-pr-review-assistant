"""Storage and HTTP integration checks, without credentials or network calls."""

import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import database
import main
from models import Base, Finding, Review, ReviewedFile
from openai_review_service import AnalysisError, AnalysisGuard
from review_persistence_service import ReviewPersistenceService, source_line_number
from review_repository import ReviewRepository
from review_schemas import AnalysisResponse, ReviewCoverage, ReviewFinding, SkippedFile, TokenUsage
from schemas import ChangedFile, PullRequestResponse
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user


URL = 'https://github.com/example/project/pull/42'
PATCH = '@@ -10,2 +10,3 @@\n context\n-old\n+new\n+another'


def pull_request():
    return PullRequestResponse(
        repository='example/project', number=42, title='Synthetic', description=None,
        author='synthetic', state='open', source_branch='feature', target_branch='main',
        changed_files=2, additions=2, deletions=1,
        files=[ChangedFile(filename='app.py', status='modified', additions=2, deletions=1,
                           patch=PATCH, patch_status='available'),
               ChangedFile(filename='image.png', status='added', additions=0, deletions=0,
                           patch=None, patch_status='unavailable')],
        files_omitted=0, incomplete=False, warnings=[],
    )


def result(*, findings=True, usage=True):
    return AnalysisResponse(
        repository='example/project', number=42, summary='Synthetic review summary.', model='synthetic-model',
        findings=[ReviewFinding(file_path='app.py', severity='High', category='Bug', title='Synthetic finding',
            explanation='Synthetic explanation.', recommended_fix='Synthetic recommendation.', diff_line=4)] if findings else [],
        usage=TokenUsage(input_tokens=10, output_tokens=5, total_tokens=15) if usage else None,
        coverage=ReviewCoverage(total_files=2, analyzed_files=['app.py'],
            skipped_files=[SkippedFile(file_path='image.png', reason='Binary file.')],
            files_not_retrieved=0, diff_characters=len(PATCH), partial=True, warnings=[]),
    )


def storage_fixture(test):
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    @event.listens_for(engine, 'connect')
    def enable_fk(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0006_require_ownership')"))
    seed_user(engine)
    test.addCleanup(engine.dispose)
    engine_patch = patch('database.get_engine', return_value=engine)
    engine_patch.start()
    test.addCleanup(engine_patch.stop)
    # Only PostgreSQL server identity SQL is mocked; tables and transactions are real.
    target_patch = patch('review_persistence_service.verify_database_target')
    target_patch.start()
    test.addCleanup(target_patch.stop)
    return engine, Owned(ReviewPersistenceService())


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.store = storage_fixture(self)

    def count(self, model):
        with Session(self.engine) as session:
            return session.scalar(select(func.count()).select_from(model))

    def test_save_and_retrieve_all_mapped_fields(self):
        self.store.check_ready()
        review_id = self.store.save(URL, pull_request(), result())
        saved = self.store.get(review_id)
        self.assertEqual(saved.pr_url, URL)
        self.assertEqual((saved.repository_owner, saved.repository_name, saved.pr_number), ('example', 'project', 42))
        self.assertEqual((saved.provider, saved.model_identifier, saved.status), ('OpenAI', 'synthetic-model', 'completed'))
        self.assertEqual((saved.input_tokens, saved.output_tokens), (10, 5))
        self.assertEqual((saved.files_analyzed, saved.diff_characters_analyzed, saved.is_partial), (1, len(PATCH), True))
        self.assertEqual(saved.summary, result().summary)
        self.assertEqual(len(saved.findings), 1)
        self.assertEqual(saved.findings[0].recommendation, 'Synthetic recommendation.')
        self.assertEqual(saved.findings[0].line_number, 11)
        self.assertEqual({f.file_path: (f.analyzed, f.skip_reason) for f in saved.reviewed_files},
                         {'app.py': (True, None), 'image.png': (False, 'Binary file.')})
        self.assertIn('Developer verification', saved.disclaimer)
        # Returned schemas are detached and still serialize after the session closes.
        self.assertIn('Synthetic finding', saved.model_dump_json())

    def test_zero_findings_and_unknown_usage(self):
        review_id = self.store.save(URL, pull_request(), result(findings=False, usage=False))
        saved = self.store.get(review_id)
        self.assertEqual(saved.findings, [])
        self.assertIsNone(saved.input_tokens)
        self.assertIsNone(saved.output_tokens)
        self.assertEqual(self.count(Review), 1)
        self.assertEqual(self.count(Finding), 0)
        self.assertEqual(self.count(ReviewedFile), 2)

    def test_history_reports_real_finding_counts(self):
        with_findings = self.store.save(URL, pull_request(), result())
        without_findings = self.store.save(URL, pull_request(), result(findings=False))
        page = self.store.list()
        self.assertEqual({item.id: item.finding_count for item in page.items},
                         {with_findings: 1, without_findings: 0})

    def test_atomic_rollback_on_child_constraint_error(self):
        invalid = result()
        invalid.findings[0].explanation = ' '
        with self.assertRaises(database.DatabaseError) as error:
            self.store.save(URL, pull_request(), invalid)
        self.assertNotIn('INSERT', str(error.exception))
        for model in (Review, Finding, ReviewedFile):
            self.assertEqual(self.count(model), 0)
        # Failed transaction does not poison the next request's session.
        self.store.save(URL, pull_request(), result(findings=False))
        self.assertEqual(self.count(Review), 1)

    def test_atomic_rollback_on_commit_error(self):
        with patch.object(Session, 'commit', side_effect=OperationalError('private-diagnostic', {}, Exception('private-diagnostic'))):
            with self.assertRaises(database.DatabaseError) as error:
                self.store.save(URL, pull_request(), result())
        self.assertNotIn('private-diagnostic', str(error.exception))
        for model in (Review, Finding, ReviewedFile):
            self.assertEqual(self.count(model), 0)

    def test_unexpected_error_also_rolls_back(self):
        original = ReviewRepository.add
        def fail_after_flush(repository, review):
            original(repository, review)
            raise RuntimeError('synthetic application failure')
        with patch.object(ReviewRepository, 'add', fail_after_flush):
            with self.assertRaises(RuntimeError):
                self.store.save(URL, pull_request(), result())
        self.assertEqual(self.count(Review), 0)
        self.assertEqual(self.count(Finding), 0)
        self.assertEqual(self.count(ReviewedFile), 0)

    def test_list_pagination_missing_id_and_limits(self):
        ids = [self.store.save(URL, pull_request(), result()) for _ in range(3)]
        first = self.store.list(limit=2)
        second = self.store.list(limit=2, offset=2)
        self.assertEqual((first.total, first.limit, first.offset), (3, 2, 0))
        self.assertEqual([r.id for r in first.items + second.items], list(reversed(ids)))
        self.assertIsNone(self.store.get(uuid4()))
        self.assertEqual(self.store.list(offset=100).items, [])
        for kwargs in ({'limit': 0}, {'limit': 101}, {'offset': -1}, {'offset': 100001}):
            with self.assertRaises(ValueError):
                self.store.list(**kwargs)

    def test_repository_does_not_commit(self):
        with Session(self.engine) as session:
            record = Review(user_id=OWNER, pr_url=URL, repository_owner='example', repository_name='project',
                            pr_number=42, provider='OpenAI', model_identifier='synthetic-model')
            ReviewRepository(session).add(record)
            self.assertIsNotNone(record.id)
            session.rollback()
        self.assertEqual(self.count(Review), 0)

    def test_readiness_failures_are_safe(self):
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='unexpected'"))
        with self.assertRaises(database.DatabaseError):
            self.store.check_ready()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='0001_initial_schema'"))
            connection.execute(text('DROP TABLE findings'))
        with self.assertRaises(database.DatabaseError):
            self.store.check_ready()

    def test_large_skipped_path_is_not_silently_truncated(self):
        response = result()
        response.coverage.skipped_files.append(SkippedFile(file_path='x' * 513, reason='Path too long.'))
        review_id = self.store.save(URL, pull_request(), response)
        saved = self.store.get(review_id)
        self.assertTrue(saved.is_partial)
        self.assertEqual(len(saved.reviewed_files), 2)

    def test_deleted_and_unreliable_diff_positions_are_null(self):
        for patch_text, position, expected in [(PATCH, 4, 11), (PATCH, 5, 12), (PATCH, 3, None),
                                               (PATCH, 1, None), (PATCH, 100, None),
                                               (None, 4, None), (PATCH, None, None),
                                               ('@@ -1 +100 @@\n-old\n+new\n@@ -20 +200 @@\n+x', 5, 200)]:
            self.assertEqual(source_line_number(patch_text, position), expected)


class PersistenceEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine, self.store = storage_fixture(self)
        main.app.dependency_overrides[main.get_review_store] = lambda: self.store
        self.addCleanup(main.app.dependency_overrides.pop, main.get_review_store, None)
        env = patch.dict(os.environ, {'OPENAI_ANALYSIS_ENABLED': 'true', 'OPENAI_API_KEY': 'mock-only-never-real'})
        env.start()
        self.addCleanup(env.stop)
        guard = patch('main.analysis_guard', AnalysisGuard(cooldown_seconds=0))
        guard.start()
        self.addCleanup(guard.stop)
        self.fetch = patch('main.GitHubService.fetch', new_callable=AsyncMock, return_value=pull_request())
        self.fetch_mock = self.fetch.start()
        self.addCleanup(self.fetch.stop)
        self.analyze = patch('main.OpenAIReviewService.analyze', new_callable=AsyncMock, return_value=result())
        self.analyze_mock = self.analyze.start()
        self.addCleanup(self.analyze.stop)
        sign_in(self)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_analysis_saves_and_history_returns_children(self):
        response = await self.client.post('/api/reviews/analyze', json={'url': URL},
                                          headers={'Origin': 'http://127.0.0.1:5173'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result().model_dump())
        self.assertIn('location', response.headers['Access-Control-Expose-Headers'].lower())
        detail = await self.client.get(response.headers['Location'])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['findings'][0]['line_number'], 11)
        self.assertEqual(len(detail.json()['reviewed_files']), 2)
        page = await self.client.get('/api/reviews?limit=1&offset=0')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()['total'], 1)
        self.assertEqual(page.json()['items'][0]['finding_count'], 1)
        self.assertEqual(page.json()['items'][0]['id'], detail.json()['id'])
        self.assertNotIn('findings', page.json()['items'][0])
        self.analyze_mock.assert_awaited_once()
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_zero_findings_http_round_trip(self):
        self.analyze_mock.return_value = result(findings=False)
        response = await self.client.post('/api/reviews/analyze', json={'url': URL})
        self.assertEqual(response.status_code, 200)
        detail = await self.client.get(response.headers['Location'])
        self.assertEqual(detail.json()['findings'], [])

    async def test_db_preflight_failure_never_calls_provider(self):
        with patch.object(self.store, 'check_ready', side_effect=database.DatabaseError('private-diagnostic')):
            response = await self.client.post('/api/reviews/analyze', json={'url': URL})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-diagnostic', response.text)
        self.assertIn('No OpenAI request was made', response.json()['detail'])
        self.analyze_mock.assert_not_awaited()
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_commit_failure_returns_safe_error_and_no_records(self):
        with patch.object(Session, 'commit', side_effect=OperationalError('private-diagnostic', {}, Exception('private-diagnostic'))):
            response = await self.client.post('/api/reviews/analyze', json={'url': URL})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-diagnostic', response.text)
        self.assertIn('another API charge', response.json()['detail'])
        self.analyze_mock.assert_awaited_once()
        self.assertEqual((await self.client.get('/api/reviews')).json()['total'], 0)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_provider_failure_never_saves(self):
        self.analyze_mock.side_effect = AnalysisError(504, 'Synthetic timeout')
        response = await self.client.post('/api/reviews/analyze', json={'url': URL})
        self.assertEqual(response.status_code, 504)
        self.assertEqual((await self.client.get('/api/reviews')).json()['total'], 0)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_history_empty_missing_and_invalid_requests(self):
        response = await self.client.get('/api/reviews')
        self.assertEqual(response.json(), {'items': [], 'total': 0, 'limit': 20, 'offset': 0})
        self.assertEqual((await self.client.get(f'/api/reviews/{uuid4()}')).status_code, 404)
        self.assertEqual((await self.client.get('/api/reviews/invalid-id')).status_code, 422)
        for query in ('limit=101', 'limit=0', 'offset=-1', 'offset=100001'):
            self.assertEqual((await self.client.get('/api/reviews?' + query)).status_code, 422)
        self.analyze_mock.assert_not_awaited()
        self.fetch_mock.assert_not_awaited()

    async def test_history_database_errors_are_safe(self):
        for name, url in [('list', '/api/reviews'), ('get', f'/api/reviews/{uuid4()}')]:
            with patch.object(self.store, name, side_effect=database.DatabaseError('private-diagnostic')):
                response = await self.client.get(url)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('private-diagnostic', response.text)

    async def test_disabled_analysis_remains_disabled_and_health_independent(self):
        with patch.dict(os.environ, {'OPENAI_ANALYSIS_ENABLED': 'false'}), \
             patch.object(self.store, 'check_ready', side_effect=AssertionError('Must not access DB')):
            response = await self.client.post('/api/reviews/analyze', json={'url': URL})
            health = await self.client.get('/health')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(health.json(), {'status': 'ok'})
        self.analyze_mock.assert_not_awaited()
        self.fetch_mock.assert_not_awaited()
