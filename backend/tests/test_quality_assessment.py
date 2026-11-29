"""Saved-only aggregation using isolated data; upstream services are forbidden."""

from contextlib import ExitStack
from datetime import timedelta
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import main
from comparison_schemas import ComparisonQuery
from quality_service import QualityAssessmentService
from static_models import StaticAnalysisRun, StaticAnalyzedFile, StaticFindingRecord
from test_review_comparison import seed, WHEN
from test_static_persistence import storage, scan_result
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user


def seed_static(engine, *, identifier=100, owner='Example', repository='Project', number=1,
                created_at=WHEN, status='completed', findings=True):
    result = scan_result(findings=findings)
    row = StaticAnalysisRun(user_id=OWNER, id=UUID(int=identifier), pr_url=f'https://github.com/{owner}/{repository}/pull/{number}',
        repository_owner=owner, repository_name=repository, pr_number=number, head_repository=result.head_repository,
        head_sha=result.head_sha, base_sha=result.base_sha, baseline_sha=result.baseline_sha, baseline_status=result.baseline_status,
        engine=result.engine, engine_version=result.engine_version, rules_version=result.rules_version, rules_sha256=result.rules_sha256,
        status=status, created_at=created_at, duration_ms=result.duration_ms, changed_files=result.changed_files,
        files_not_retrieved=result.files_not_retrieved, warnings=result.warnings, disclaimer=result.disclaimer,
        findings=[StaticFindingRecord(**item.model_dump(exclude={'severity'}), normalized_severity=item.severity, revision_side=side)
            for side, items in [('head', result.findings), ('baseline', result.baseline_findings)] for item in items],
        files=[StaticAnalyzedFile(**item.model_dump()) for item in result.files])
    with Session(engine) as session: session.add(row); session.commit()
    return UUID(int=identifier)


class QualityServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine, _ = storage(self)
        self.service = Owned(QualityAssessmentService())
        self.query = ComparisonQuery(repository='example/project', pr_number=1)

    def test_all_sources_preserve_order_identifiers_metadata_and_provenance(self):
        for provider, identifier in [('Gemini', 3), ('OpenAI', 1), ('Anthropic', 2)]:
            seed(self.engine, provider=provider, identifier=identifier, findings=['High'], model=f'synthetic-{provider}')
        scan_id = seed_static(self.engine)
        result = self.service.assess(self.query)
        self.assertEqual(result.status, 'available')
        self.assertEqual([slot.provider for slot in result.ai.providers], ['OpenAI', 'Anthropic', 'Gemini'])
        self.assertEqual([slot.review.review_id for slot in result.ai.providers], [UUID(int=i) for i in (1, 2, 3)])
        self.assertEqual(result.ai.providers[0].review.findings[0].id, UUID(int=101))
        self.assertEqual(result.ai.providers[1].review.model_identifier, 'synthetic-Anthropic')
        scan = result.static_analysis.scan
        self.assertEqual(scan.id, scan_id)
        self.assertEqual({f.revision_side for f in scan.findings}, {'head', 'baseline'})
        self.assertEqual(scan.findings[0].original_severity, 'WARNING')
        self.assertEqual(scan.findings[0].normalized_severity, 'High')
        self.assertEqual(scan.findings[0].rule_id, 'capstone.python.dynamic-eval')
        self.assertEqual(scan.findings[0].analysis_revision, scan.head_sha)
        self.assertEqual(scan.findings[1].analysis_revision, scan.baseline_sha)
        self.assertIsNotNone(scan.findings[0].id)
        self.assertEqual(len(scan.files), 2)

    def test_static_only_retains_explicit_all_missing_ai_slots(self):
        seed_static(self.engine, findings=False)
        result = self.service.assess(self.query)
        self.assertEqual(result.ai.available_providers, [])
        self.assertEqual(result.ai.missing_providers, ['OpenAI', 'Anthropic', 'Gemini'])
        self.assertTrue(all(s.status == 'missing' and s.review is None for s in result.ai.providers))
        self.assertEqual(result.static_analysis.status, 'available')
        self.assertEqual(result.static_analysis.scan.findings, [])

    def test_ai_only_zero_findings_is_not_a_missing_review(self):
        seed(self.engine, provider='Anthropic', findings=())
        result = self.service.assess(self.query)
        self.assertEqual(result.ai.providers[1].status, 'available')
        self.assertEqual(result.ai.providers[1].review.finding_count, 0)
        self.assertEqual(result.static_analysis.status, 'missing')
        self.assertIsNone(result.static_analysis.scan)

    def test_no_saved_results_is_empty_with_all_missing_slots(self):
        result = self.service.assess(self.query)
        self.assertEqual(result.status, 'empty')
        self.assertEqual(result.static_analysis.status, 'missing')
        self.assertTrue(all(s.status == 'missing' for s in result.ai.providers))

    def test_repository_and_pr_identity_are_isolated_and_case_normalized(self):
        for i, owner, repository, number in [(1, 'Other', 'Project', 1), (2, 'Example', 'Other', 1), (3, 'Example', 'Project', 2)]:
            seed(self.engine, identifier=i, owner=owner, repository=repository, number=number)
            seed_static(self.engine, identifier=100+i, owner=owner, repository=repository, number=number)
        self.assertEqual(self.service.assess(self.query).status, 'empty')
        expected = seed_static(self.engine, identifier=200)
        result = self.service.assess(ComparisonQuery(repository='EXAMPLE/pRoJeCt', pr_number=1))
        self.assertEqual(result.repository, 'example/project')
        self.assertEqual(result.static_analysis.scan.id, expected)

    def test_latest_completed_timestamp_uuid_and_legacy_claude_selection(self):
        seed(self.engine, provider='Claude', identifier=1, created_at=WHEN-timedelta(days=1))
        seed(self.engine, provider='Anthropic', identifier=2)
        seed(self.engine, provider='Claude', identifier=3)
        seed(self.engine, provider='Anthropic', identifier=4, status='failed', created_at=WHEN+timedelta(days=1))
        for identifier, when, status in [(100, WHEN-timedelta(days=1), 'completed'), (101, WHEN, 'completed'),
            (102, WHEN, 'completed'), (103, WHEN+timedelta(days=1), 'partial'), (104, WHEN+timedelta(days=2), 'unavailable')]:
            seed_static(self.engine, identifier=identifier, created_at=when, status=status)
        result = self.service.assess(self.query)
        self.assertEqual(result.ai.providers[1].review.review_id, UUID(int=3))
        self.assertEqual(result.static_analysis.scan.id, UUID(int=102))

    def test_partial_ai_coverage_is_preserved_and_partial_static_is_not_selected(self):
        seed(self.engine, partial=True, files=[('file.py', False)])
        seed_static(self.engine, status='partial')
        result = self.service.assess(self.query)
        self.assertTrue(result.ai.providers[0].review.coverage.is_partial)
        self.assertEqual(len(result.ai.providers[0].review.coverage.skipped_files), 1)
        self.assertEqual(result.static_analysis.status, 'missing')

    def test_revision_unknown_and_missing_metrics_are_not_inferred(self):
        seed(self.engine)
        seed_static(self.engine)
        result = self.service.assess(self.query)
        self.assertEqual(result.revision_alignment, 'unknown')
        self.assertIsNone(result.historical_ai_revision)
        self.assertIsNone(result.ai.providers[0].review.estimated_cost_usd)
        self.assertIsNone(result.ai.providers[0].review.usage.total_tokens)
        self.assertNotIn('unique_defect_count', result.model_dump())
        self.assertIn('not stored', ' '.join(result.limitations))


class QualityAPITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self): self.engine, _ = storage(self)

    async def test_get_uses_only_selects_without_upstream_calls(self):
        seed(self.engine); seed_static(self.engine)
        statements = []
        @event.listens_for(self.engine, 'before_cursor_execute')
        def capture(_, __, statement, *args): statements.append(statement)
        with ExitStack() as stack:
            forbidden = [stack.enter_context(patch(target, new_callable=AsyncMock, side_effect=AssertionError('No upstream calls')))
                for target in ('main.GitHubService.fetch', 'main.OpenAIReviewService.analyze', 'main.ClaudeReviewService.analyze',
                    'main.GeminiReviewService.analyze', 'static_service.StaticAnalysisService.analyze')]
            sign_in(self)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                response = await client.get('/api/quality-assessment?repository=Example%2FProject&pr_number=1')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['repository'], 'example/project')
            for mock in forbidden: mock.assert_not_awaited()
        self.assertTrue(statements)
        self.assertTrue(all(s.lstrip().upper().startswith('SELECT') for s in statements))

    async def test_empty_response_is_success_and_parameters_validate_before_database_access(self):
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
            response = await client.get('/api/quality-assessment?repository=example/project&pr_number=1')
            self.assertEqual(response.status_code, 200); self.assertEqual(response.json()['status'], 'empty')
            with patch('quality_service.ReviewRepository.latest_completed_for_pr', side_effect=AssertionError('Do not query invalid input')):
                for query in ('', 'repository=a/b&pr_number=0', 'repository=a/b&pr_number=1.0',
                    'repository=a/b/c&pr_number=1', 'repository=a/b&pr_number=1&unknown=yes'):
                    self.assertEqual((await client.get('/api/quality-assessment?'+query)).status_code, 422)

    async def test_database_failure_is_sanitized_and_never_masked_as_missing(self):
        for target in ('quality_service.ReviewRepository.latest_completed_for_pr', 'quality_service.StaticAnalysisRepository.latest_completed_for_pr'):
            with patch(target, side_effect=OperationalError('private-query', {}, Exception('private-diagnostic'))):
                sign_in(self)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                    response = await client.get('/api/quality-assessment?repository=example/project&pr_number=1')
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn('private', response.text)
