"""Cross-provider location contracts over synthetic SDK responses only.

An absent position is not an invalid position. Removed-line positions remain
valid patch references; persistence must never invent a head source location.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx2

from claude_review_service import ClaudeReviewService, ClaudeSettings
from gemini_review_service import GeminiReviewService, GeminiSettings
from openai_review_service import OpenAIReviewService, ReviewSettings
from review_common import AnalysisError, changed_line_positions
from review_persistence_service import source_line_number
from test_openai_reviews import pull_request, provider_response, FINDING, PATCH
from test_claude_reviews import response as claude_response
from test_gemini_reviews import response as gemini_response
from demo_guard.core import SafetyError
from demo_guard.runner import result_valid


class FindingLocationContracts(unittest.IsolatedAsyncioTestCase):
    async def normalized(self, provider, position):
        model, service, settings, response = {
            'openai': ('gpt-6-luna', OpenAIReviewService, ReviewSettings, provider_response),
            'claude': ('claude-haiku-5-5', ClaudeReviewService, ClaudeSettings, claude_response),
            'gemini': ('gemini-3.6-flash', GeminiReviewService, GeminiSettings, gemini_response),
        }[provider]
        finding = FINDING | {'diff_line': position}
        body = response(findings=[finding])
        if provider == 'gemini':
            body['modelVersion'] = model
        pr = pull_request()
        pr.repository = 'krenares/ai-pr-review-test-cases'
        pr.number = 18
        calls = []
        def respond(request):
            calls.append(request)
            return httpx2.Response(200, json=body)
        config = settings(enabled=True, api_key='synthetic-nonfunctional-test-value', model=model)
        with patch('httpx2.AsyncHTTPTransport.handle_async_request', side_effect=AssertionError('Network forbidden')):
            result = await service(config, httpx2.MockTransport(respond)).analyze(pr)
        self.assertEqual(len(calls), 1)
        slot = dict(model=model, pr_number=18, diff_characters=len(PATCH), per_request_reservation_ceiling_usd='0.019')
        plan = SimpleNamespace(data={'pricing': {'models': {model: dict(input_rate='0.75', output_rate='3.75', reservation_input_cost_multiplier='1')}}})
        observed = dict(http_status=200, model=model, usage=dict(input_tokens=100, output_tokens=50, total_tokens=150))
        return result, plan, slot, observed

    async def test_added_removed_and_missing_locations_remain_distinct(self):
        self.assertEqual(changed_line_positions(PATCH), {2, 3})
        for provider in ('openai', 'claude', 'gemini'):
            for position, source in ((3, 1), (2, None), (None, None)):
                with self.subTest(provider=provider, position=position):
                    result, plan, slot, observed = await self.normalized(provider, position)
                    self.assertEqual(result.findings[0].diff_line, position)
                    self.assertFalse(result.coverage.partial)
                    self.assertFalse(result.coverage.warnings)
                    self.assertEqual(source_line_number(PATCH, position), source)
                    result_valid(plan, slot, result.model_dump(mode='json'), observed)

    async def test_header_context_and_out_of_bounds_fail_closed_without_remapping(self):
        for provider in ('openai', 'claude', 'gemini'):
            for position in (1, 4, 999):
                with self.subTest(provider=provider, position=position):
                    result, plan, slot, observed = await self.normalized(provider, position)
                    self.assertIsNone(result.findings[0].diff_line)
                    self.assertTrue(result.coverage.partial)
                    self.assertIn('An unreliable diff line reference was removed.', result.coverage.warnings)
                    with self.assertRaises(SafetyError) as error:
                        result_valid(plan, slot, result.model_dump(mode='json'), observed)
                    self.assertEqual(error.exception.code, 'FINDING_LOCATION')

    async def test_malformed_positions_reject_response(self):
        for provider in ('openai', 'claude', 'gemini'):
            for position in (0, -1, {'line': 3}):
                with self.subTest(provider=provider, position=position), self.assertRaises(AnalysisError):
                    await self.normalized(provider, position)
