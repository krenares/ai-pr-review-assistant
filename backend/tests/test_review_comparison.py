"""Read-only comparison checks using synthetic, isolated database rows."""

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from comparison_schemas import ComparisonQuery
import main
from models import Finding, Review, ReviewedFile
from review_comparison_service import ComparisonNotFoundError, ReviewComparisonService
from test_review_persistence import storage_fixture
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user

WHEN = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def seed(engine, *, provider='OpenAI', owner='Example', repository='Project', number=1,
         identifier=1, created_at=WHEN, status='completed', findings=(), files=(),
         input_tokens=None, output_tokens=None, files_analyzed=0, diff_characters=0,
         partial=False, model='synthetic-model'):
    row = Review(user_id=OWNER,
        id=UUID(int=identifier), pr_url=f'https://github.com/{owner}/{repository}/pull/{number}',
        repository_owner=owner, repository_name=repository, pr_number=number,
        provider=provider, model_identifier=model, status=status, summary='Synthetic review.',
        created_at=created_at, input_tokens=input_tokens, output_tokens=output_tokens,
        files_analyzed=files_analyzed, diff_characters_analyzed=diff_characters, is_partial=partial,
        findings=[Finding(id=UUID(int=identifier * 100 + index), file_path=f'file{index}.py', severity=severity,
                          category='Bug', title='Synthetic finding', explanation='Synthetic explanation.',
                          recommendation='Synthetic recommendation.', line_number=None)
                  for index, severity in enumerate(findings, 1)],
        reviewed_files=[ReviewedFile(file_path=path, analyzed=analyzed,
                                    skip_reason=None if analyzed else 'Synthetic skip reason.')
                        for path, analyzed in files],
    )
    with Session(engine) as session:
        session.add(row)
        session.commit()
    return UUID(int=identifier)


class ComparisonServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine, _ = storage_fixture(self)
        self.service = Owned(ReviewComparisonService())
        self.query = ComparisonQuery(repository='example/project', pr_number=1)

    def test_all_three_providers_have_stable_order_and_distinct_models(self):
        for provider, identifier, model in [('Gemini', 3, 'synthetic-gemini'),
                                             ('OpenAI', 1, 'synthetic-openai'),
                                             ('Anthropic', 2, 'synthetic-claude')]:
            seed(self.engine, provider=provider, identifier=identifier, model=model)
        response = self.service.compare(self.query)
        self.assertEqual(response.available_providers, ['OpenAI', 'Anthropic', 'Gemini'])
        self.assertEqual(response.missing_providers, [])
        self.assertEqual([item.provider for item in response.providers], ['OpenAI', 'Anthropic', 'Gemini'])
        self.assertEqual([item.review.model_identifier for item in response.providers],
                         ['synthetic-openai', 'synthetic-claude', 'synthetic-gemini'])
        self.assertEqual([item.review.review_id for item in response.providers], [UUID(int=n) for n in (1, 2, 3)])
        self.assertTrue(all(item.review.created_at == WHEN for item in response.providers))

    def test_two_missing_providers_are_explicit_not_zero_reviews(self):
        seed(self.engine, provider='Gemini')
        response = self.service.compare(self.query)
        self.assertEqual(response.available_providers, ['Gemini'])
        self.assertEqual(response.missing_providers, ['OpenAI', 'Anthropic'])
        for item in response.providers[:2]:
            self.assertEqual(item.status, 'missing')
            self.assertIsNone(item.review)

    def test_one_missing_provider(self):
        seed(self.engine)
        seed(self.engine, provider='Gemini', identifier=2)
        self.assertEqual(self.service.compare(self.query).missing_providers, ['Anthropic'])

    def test_case_normalization_keeps_repository_and_pr_boundaries(self):
        wanted = seed(self.engine, owner='Example', repository='Project')
        for identifier, owner, repository, number in [(2, 'Other', 'Project', 1),
                (3, 'Example', 'Other', 1), (4, 'Example', 'Project', 2),
                (5, 'example-project', 'Other', 1)]:
            seed(self.engine, identifier=identifier, owner=owner, repository=repository, number=number,
                 provider='Gemini', created_at=WHEN + timedelta(days=1))
        query = ComparisonQuery(repository='EXAMPLE/pRoJeCt', pr_number=1)
        response = self.service.compare(query)
        self.assertEqual(response.repository, 'example/project')
        self.assertEqual(response.pr_number, 1)
        self.assertEqual(response.available_providers, ['OpenAI'])
        self.assertEqual(response.providers[0].review.review_id, wanted)

    def test_latest_completed_wins_using_timestamp_then_uuid(self):
        seed(self.engine, identifier=100, created_at=WHEN - timedelta(days=1))
        seed(self.engine, identifier=1, model='newer-time')
        selected = seed(self.engine, identifier=2, model='uuid-tie-winner')
        seed(self.engine, identifier=3, status='pending', created_at=WHEN + timedelta(days=1))
        seed(self.engine, identifier=4, status='failed', created_at=WHEN + timedelta(days=2))
        first = self.service.compare(self.query).providers[0].review
        second = self.service.compare(self.query).providers[0].review
        self.assertEqual(first.review_id, selected)
        self.assertEqual(first.model_identifier, 'uuid-tie-winner')
        self.assertEqual(first.model_dump(), second.model_dump())

    def test_legacy_claude_alias_shares_anthropic_partition(self):
        seed(self.engine, provider='Anthropic', identifier=1)
        selected = seed(self.engine, provider='Claude', identifier=2, model='legacy-latest')
        response = self.service.compare(self.query)
        self.assertEqual(response.available_providers, ['Anthropic'])
        self.assertEqual(response.providers[1].review.review_id, selected)
        self.assertEqual(response.providers[1].review.stored_provider, 'Claude')
        self.assertEqual(response.providers[1].review.model_identifier, 'legacy-latest')

    def test_provider_is_not_inferred_from_model_name(self):
        seed(self.engine, model='claude-model-name-does-not-change-provider')
        self.assertEqual(self.service.compare(self.query).available_providers, ['OpenAI'])

    def test_zero_findings_and_mixed_severity_counts(self):
        seed(self.engine)
        seed(self.engine, provider='Gemini', identifier=2, findings=['Low', 'High', 'Critical', 'Medium', 'High'])
        response = self.service.compare(self.query)
        empty = response.providers[0].review
        mixed = response.providers[2].review
        self.assertEqual(empty.finding_count, 0)
        self.assertEqual(empty.findings, [])
        self.assertEqual(empty.finding_counts_by_severity, {'Critical':0, 'High':0, 'Medium':0, 'Low':0})
        self.assertEqual(mixed.finding_count, 5)
        self.assertEqual(mixed.finding_counts_by_severity, {'Critical':1, 'High':2, 'Medium':1, 'Low':1})
        self.assertEqual([f.severity for f in mixed.findings], ['Critical', 'High', 'High', 'Medium', 'Low'])
        self.assertEqual(mixed.findings[0].recommendation, 'Synthetic recommendation.')
        self.assertIsNone(mixed.findings[0].line_number)

    def test_partial_file_coverage_and_unknown_metrics(self):
        seed(self.engine, partial=True, files_analyzed=1, diff_characters=123,
             files=[('z.py', True), ('binary.png', False), ('a.py', True)])
        coverage = self.service.compare(self.query).providers[0].review.coverage
        # Stored coverage counts are preserved, not silently recomputed from file rows.
        self.assertEqual(coverage.files_analyzed, 1)
        self.assertEqual(coverage.diff_characters_analyzed, 123)
        self.assertTrue(coverage.is_partial)
        self.assertEqual(coverage.analyzed_files, ['a.py', 'z.py'])
        self.assertEqual([file.file_path for file in coverage.reviewed_files], ['a.py', 'binary.png', 'z.py'])
        self.assertEqual(coverage.skipped_files[0].skip_reason, 'Synthetic skip reason.')
        self.assertEqual(coverage.file_details_status, 'available')
        self.assertIsNone(coverage.total_pr_files)
        self.assertIsNone(coverage.files_not_retrieved)
        self.assertIsNone(coverage.coverage_percentage)

    def test_unknown_file_details_do_not_claim_full_coverage(self):
        seed(self.engine, files_analyzed=2, diff_characters=99, partial=False)
        review = self.service.compare(self.query).providers[0].review
        self.assertFalse(review.coverage.is_partial)
        self.assertEqual(review.coverage.files_analyzed, 2)
        self.assertEqual(review.coverage.file_details_status, 'not_recorded')
        self.assertIsNone(review.coverage.analyzed_files)
        self.assertIsNone(review.coverage.skipped_files)
        self.assertIsNone(review.coverage.coverage_percentage)

    def test_known_and_missing_usage_and_costs(self):
        seed(self.engine, input_tokens=10, output_tokens=5)
        seed(self.engine, provider='Anthropic', identifier=2, output_tokens=7)
        seed(self.engine, provider='Gemini', identifier=3)
        reviews = [item.review for item in self.service.compare(self.query).providers]
        self.assertEqual(reviews[0].usage.total_tokens, 15)
        self.assertEqual(reviews[0].usage.total_tokens_source, 'derived_from_stored_input_output')
        self.assertIsNone(reviews[1].usage.input_tokens)
        self.assertEqual(reviews[1].usage.output_tokens, 7)
        self.assertIsNone(reviews[1].usage.total_tokens)
        self.assertIsNone(reviews[2].usage.input_tokens)
        for review in reviews:
            self.assertIsNone(review.usage.thinking_tokens)
            self.assertEqual(review.usage.thinking_tokens_status, 'not_stored')
            self.assertIsNone(review.estimated_cost_usd)
            self.assertEqual(review.cost_status, 'not_stored')

    def test_known_zero_usage_is_not_missing(self):
        seed(self.engine, input_tokens=0, output_tokens=0)
        usage = self.service.compare(self.query).providers[0].review.usage
        self.assertEqual(usage.total_tokens, 0)
        self.assertEqual(usage.total_tokens_source, 'derived_from_stored_input_output')

    def test_no_completed_reviews_is_not_found(self):
        with self.assertRaises(ComparisonNotFoundError): self.service.compare(self.query)
        seed(self.engine, status='pending')
        seed(self.engine, identifier=2, status='failed')
        with self.assertRaises(ComparisonNotFoundError): self.service.compare(self.query)

    def test_query_validation(self):
        for repository in ('', 'owner', 'owner/repo/extra', 'https://github.com/owner/repo',
                           'owner/repo?x=1', 'owner/..', 'owner/.', 'owner/repo ', 'owner space/repo',
                           'x' * 101 + '/repo', 'owner/' + 'x' * 101):
            with self.subTest(repository=repository), self.assertRaises(ValidationError):
                ComparisonQuery(repository=repository, pr_number=1)
        for number in (0, -1, 2147483648, '1.0', 'abc'):
            with self.assertRaises(ValidationError): ComparisonQuery(repository='owner/repo', pr_number=number)


class ComparisonEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine, _ = storage_fixture(self)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for target in ('main.GitHubService.fetch', 'main.OpenAIReviewService.analyze',
                       'main.ClaudeReviewService.analyze', 'main.GeminiReviewService.analyze'):
            mock = self.stack.enter_context(patch(target, new_callable=AsyncMock,
                                                 side_effect=AssertionError('Upstream calls forbidden')))
            self.addCleanup(mock.assert_not_awaited)
        sign_in(self)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_route_returns_comparison_with_select_statements_only(self):
        review_id = seed(self.engine, input_tokens=10, output_tokens=5)
        statements = []
        def only_select(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)
            self.assertTrue(statement.lstrip().upper().startswith('SELECT'))
        event.listen(self.engine, 'before_cursor_execute', only_select)
        try:
            response = await self.client.get('/api/reviews/comparison?repository=EXAMPLE/PROJECT&pr_number=1')
        finally:
            event.remove(self.engine, 'before_cursor_execute', only_select)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['providers'][0]['review']['review_id'], str(review_id))
        self.assertEqual(response.json()['missing_providers'], ['Anthropic', 'Gemini'])
        self.assertEqual(response.json()['repository'], 'example/project')
        self.assertEqual(len(statements), 4)  # Schema-capability SELECT, latest parents, findings, reviewed files.
        detail = await self.client.get('/api/reviews/' + str(review_id))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['provider'], 'OpenAI')
        self.assertEqual((await self.client.get('/api/reviews')).json()['total'], 1)

    async def test_missing_completed_reviews_return_404(self):
        response = await self.client.get('/api/reviews/comparison?repository=example/project&pr_number=1')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('uuid', response.text.lower())

    async def test_invalid_or_missing_query_returns_422_before_database(self):
        queries = ('', '?repository=example/project', '?pr_number=1', '?repository=owner&pr_number=1',
                   '?repository=owner/repo&pr_number=0', '?repository=owner/repo&pr_number=-1',
                   '?repository=owner/repo&pr_number=1.0', '?repository=owner/repo&pr_number=2147483648',
                   '?repository=owner/repo&pr_number=1&provider=gemini')
        with patch('review_comparison_service.ReviewRepository.latest_completed_for_pr') as fetch:
            for query in queries:
                response = await self.client.get('/api/reviews/comparison' + query)
                self.assertEqual(response.status_code, 422)
            fetch.assert_not_called()

    async def test_database_errors_are_sanitized(self):
        with patch('review_comparison_service.ReviewRepository.latest_completed_for_pr',
                   side_effect=OperationalError('private-database-diagnostic', {}, Exception('private-database-diagnostic'))):
            response = await self.client.get('/api/reviews/comparison?repository=example/project&pr_number=1')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'detail':'Review storage is unavailable.'})
        self.assertNotIn('private-database-diagnostic', response.text)

    async def test_endpoint_does_not_enable_live_providers(self):
        seed(self.engine)
        response = await self.client.get('/api/reviews/comparison?repository=example/project&pr_number=1')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(main.ReviewSettings().enabled)
        self.assertFalse(main.ClaudeSettings().enabled)
        self.assertFalse(main.GeminiSettings().enabled)
