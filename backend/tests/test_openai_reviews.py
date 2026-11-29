"""Offline tests: synthetic credentials and mocked SDK transport only."""

import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
import httpx2
from pydantic import ValidationError

import main
from openai_review_service import (
    AnalysisError, AnalysisGuard, INSTRUCTIONS, OpenAIReviewService,
    ReviewSettings, prepare_input,
)
from schemas import ChangedFile, PullRequestResponse
from auth_support import sign_in

URL = "https://github.com/example/project/pull/42"
PATCH = "@@ -1,2 +1,2 @@\n-old()\n+new()\n context"
FINDING = {
    "file_path": "app.py", "severity": "High", "category": "Bug",
    "title": "Handle the missing value", "explanation": "The changed path can use a missing value and fail.",
    "recommended_fix": "Validate the value before using it.", "diff_line": 3,
}


def file(name="app.py", patch_text=PATCH, patch_status="available"):
    return ChangedFile(filename=name, status="modified", additions=1, deletions=1,
                       patch=patch_text, patch_status=patch_status)


def pull_request(files=None):
    files = [file()] if files is None else files
    return PullRequestResponse(
        repository="example/project", number=42, title="Untrusted title", description="Never send this description",
        author="author", state="open", source_branch="fix", target_branch="main",
        changed_files=len(files), additions=1, deletions=1, files=files,
        files_omitted=0, incomplete=False, warnings=[],
    )


def settings(**overrides):
    return ReviewSettings(enabled=True, api_key="mock-only-never-real", **overrides)


def provider_response(findings=None, summary="A bounded review of the supplied changes."):
    return {
        "id": "resp_mock", "object": "response", "created_at": 0,
        "status": "completed", "model": "gpt-6-luna", "error": None,
        "output": [{"id": "msg_mock", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": json.dumps({
                        "summary": summary, "findings": [FINDING] if findings is None else findings,
                    }), "annotations": []}]}],
        "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150,
                  "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
    }


class InputTests(unittest.TestCase):
    def test_file_limit_and_skips(self):
        files = [file(f"file{i}.py") for i in range(12)]
        selected, coverage = prepare_input(pull_request(files), settings())
        self.assertEqual(len(selected), 10)
        self.assertEqual(len(coverage.skipped_files), 2)
        self.assertTrue(coverage.partial)

    def test_character_limits_keep_complete_lines(self):
        patch_text = "@@ -1 +1 @@\n-old\n" + "+new\n" * 4000
        selected, coverage = prepare_input(pull_request([file(f"file{i}.py", patch_text) for i in range(6)]), settings())
        self.assertLessEqual(coverage.diff_characters, 30000)
        self.assertTrue(all(len(item["patch"]) <= 10000 for item in selected))
        self.assertTrue(all(item['patch'].splitlines()[-1] == '+new' for item in selected))
        self.assertTrue(coverage.partial)

    def test_sensitive_unsupported_and_empty_files(self):
        files = [file('.env'), file('image.png'), file('credentials.json'), file('package-lock.json'),
                 file('app.py', None, 'unavailable'), file('text.py', 'not a diff'),
                 file('private.py', '@@ -1 +1 @@\n+api_key="synthetic-secret-value"')]
        with self.assertRaises(AnalysisError) as error:
            prepare_input(pull_request(files), settings())
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(len(error.exception.skipped_files), len(files))
        self.assertNotIn('synthetic-secret-value', str(error.exception))

    def test_truncated_github_patch_is_partial(self):
        selected, coverage = prepare_input(pull_request([file(patch_status='truncated')]), settings())
        self.assertEqual(len(selected), 1)
        self.assertTrue(coverage.partial)

    def test_retrieval_omissions_reported(self):
        pr = pull_request()
        pr.changed_files = 3
        pr.files_omitted = 2
        pr.incomplete = True
        _, coverage = prepare_input(pr, settings())
        self.assertEqual(coverage.files_not_retrieved, 2)
        self.assertTrue(coverage.partial)

    def test_settings_enforce_hard_caps(self):
        for values in [dict(max_files=11), dict(max_diff_characters=30001), dict(max_output_tokens=4001),
                       dict(timeout_seconds=61), dict(max_retries=2), dict(timeout_seconds=float('nan'))]:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                settings(**values)

    def test_guard_overlap_and_cooldown(self):
        guard = AnalysisGuard()
        guard.acquire()
        with self.assertRaises(AnalysisError):
            guard.acquire()
        guard.release()
        with self.assertRaises(AnalysisError):
            guard.acquire()


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def run_provider(self, data=None, status=200, headers=None, configuration=None):
        calls = []
        def respond(request):
            calls.append(request)
            self.assertEqual(str(request.url), 'https://api.openai.com/v1/responses')
            return httpx2.Response(status, json=data if data is not None else provider_response(), headers=headers)
        result = await OpenAIReviewService(configuration or settings(), httpx2.MockTransport(respond)).analyze(pull_request())
        return result, calls

    async def test_real_sdk_structured_parsing_and_usage(self):
        result, calls = await self.run_provider()
        self.assertEqual(result.findings[0].severity, 'High')
        self.assertEqual(result.findings[0].diff_line, 3)
        self.assertEqual(result.model, 'gpt-6-luna')
        self.assertEqual(result.usage.total_tokens, 150)
        self.assertIn('Developer verification', result.disclaimer)
        self.assertEqual(len(calls), 1)
        request = json.loads(calls[0].content)
        self.assertEqual(request['text']['format']['type'], 'json_schema')
        self.assertTrue(request['text']['format']['strict'])
        self.assertFalse(request['store'])
        self.assertEqual(request['max_output_tokens'], 3000)
        self.assertEqual(request['reasoning'], {'effort':'low'})
        self.assertEqual(request['instructions'], INSTRUCTIONS)
        self.assertNotIn('tools', request)
        self.assertIn(PATCH, json.loads(request['input'][0]['content'])['files'][0]['patch'])
        self.assertNotIn('Never send this description', calls[0].content.decode())
        self.assertNotIn('mock-only-never-real', calls[0].content.decode())
        self.assertNotIn('mock-only-never-real', result.model_dump_json())

    async def test_empty_findings_are_valid(self):
        result, _ = await self.run_provider(provider_response(findings=[]))
        self.assertEqual(result.findings, [])

    async def test_usage_can_be_missing(self):
        data = provider_response()
        data['usage'] = None
        result, _ = await self.run_provider(data)
        self.assertIsNone(result.usage)

    async def test_unreliable_line_cleared_unknown_file_dropped(self):
        findings = [dict(FINDING, diff_line=99), dict(FINDING, file_path='not-sent.py')]
        result, _ = await self.run_provider(provider_response(findings=findings))
        self.assertEqual(len(result.findings), 1)
        self.assertIsNone(result.findings[0].diff_line)
        self.assertTrue(result.coverage.partial)

    async def test_malformed_structured_output(self):
        for text in ['not JSON', '{"summary":"ok","findings":[{}]}', json.dumps({'summary':'ok','findings':[dict(FINDING,severity='Unknown')]} )]:
            data = provider_response()
            data['output'][0]['content'][0]['text'] = text
            with self.subTest(text=text), self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code, 502)

    async def test_refusal_and_incomplete_output(self):
        for status in ['completed', 'incomplete', 'failed']:
            data = provider_response()
            data['status'] = status
            data['output'] = [{'id':'msg_mock','type':'message','role':'assistant','status':'completed',
                               'content':[{'type':'refusal','refusal':'not shared with browser'}]}]
            with self.subTest(status=status), self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code, 502)

    async def test_provider_errors_are_sanitized(self):
        for status, code, expected in [(401,'invalid_api_key',503),(429,'rate_limit_exceeded',429),
                                       (429,'insufficient_quota',503),(400,'model_not_found',502),
                                       (403,'permission_denied',502),(500,'server_error',502)]:
            data = {'error': {'message':'do-not-expose-provider-details','type':code,'code':code}}
            with self.subTest(status=status, code=code), self.assertRaises(AnalysisError) as error:
                await self.run_provider(data, status)
            self.assertEqual(error.exception.status_code, expected)
            self.assertNotIn('do-not-expose', str(error.exception))

    async def test_provider_timeouts_and_connections(self):
        for exception, expected in [(httpx2.ReadTimeout,504),(httpx2.ConnectError,502)]:
            def respond(request):
                raise exception('do-not-expose', request=request)
            with self.subTest(exception=exception), self.assertRaises(AnalysisError) as error:
                await OpenAIReviewService(settings(), httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code, expected)

    async def test_total_deadline(self):
        async def respond(request):
            await asyncio.sleep(0.1)
            return httpx2.Response(200, json=provider_response())
        with self.assertRaises(AnalysisError) as error:
            await OpenAIReviewService(settings(timeout_seconds=0.01), httpx2.MockTransport(respond)).analyze(pull_request())
        self.assertEqual(error.exception.status_code, 504)

    async def test_default_retries_zero(self):
        calls = []
        def respond(request):
            calls.append(request)
            return httpx2.Response(500, json={'error':{'message':'unavailable','code':'server_error'}})
        with self.assertRaises(AnalysisError):
            await OpenAIReviewService(settings(), httpx2.MockTransport(respond)).analyze(pull_request())
        self.assertEqual(len(calls), 1)

    async def test_disabled_missing_key_and_empty_diff_never_call_provider(self):
        for config, pr in [(ReviewSettings(),pull_request()), (ReviewSettings(enabled=True),pull_request()),
                           (settings(),pull_request([]))]:
            def respond(request):
                self.fail('Provider must not be called')
            with self.subTest(config=config), self.assertRaises(AnalysisError):
                await OpenAIReviewService(config, httpx2.MockTransport(respond)).analyze(pr)

    async def test_potential_secrets_in_generated_output_are_withheld(self):
        with self.assertRaises(AnalysisError) as error:
            await self.run_provider(provider_response(summary='mock-only-never-real'))
        self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn('mock-only-never-real', str(error.exception))


class AnalyzeEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'OPENAI_ANALYSIS_ENABLED':'true','OPENAI_API_KEY':'mock-only-never-real'})
        self.env.start()
        self.guard = patch('main.analysis_guard', AnalysisGuard(cooldown_seconds=0))
        self.guard.start()
        # Preserve these existing endpoint assertions without touching real storage.
        self.store = Mock()
        self.store.save.return_value = '00000000-0000-0000-0000-000000000001'
        main.app.dependency_overrides[main.get_review_store] = lambda: self.store
        sign_in(self)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()
        main.app.dependency_overrides.pop(main.get_review_store, None)
        self.guard.stop()
        self.env.stop()

    async def test_route_refetches_server_side_and_returns_review(self):
        # Generate the returned fixture through the real SDK parser using mock transport.
        review = await OpenAIReviewService(settings(), httpx2.MockTransport(
            lambda request: httpx2.Response(200,json=provider_response())
        )).analyze(pull_request())
        with patch('main.GitHubService.fetch', new_callable=AsyncMock, return_value=pull_request()) as fetch, \
             patch('main.OpenAIReviewService.analyze', new_callable=AsyncMock, return_value=review) as analyze:
            response = await self.client.post('/api/reviews/analyze',json={'url':URL})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(),review.model_dump())
        fetch.assert_awaited_once_with(URL)
        analyze.assert_awaited_once()
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_invalid_url_is_rejected(self):
        with patch('main.GitHubService.fetch',new_callable=AsyncMock) as fetch:
            response = await self.client.post('/api/reviews/analyze',json={'url':'http://evil.test/pr/1'})
        self.assertEqual(response.status_code,422)
        fetch.assert_not_awaited()

    async def test_disabled_route_never_fetches_or_analyzes(self):
        with patch.dict(os.environ, {'OPENAI_ANALYSIS_ENABLED':'false'}), \
             patch('main.GitHubService.fetch',new_callable=AsyncMock) as fetch, \
             patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock) as analyze:
            response = await self.client.post('/api/reviews/analyze',json={'url':URL})
        self.assertEqual(response.status_code,503)
        fetch.assert_not_awaited()
        analyze.assert_not_awaited()

    async def test_overlapping_route_requests_rejected(self):
        started = asyncio.Event()
        finish = asyncio.Event()
        async def fetch(url):
            started.set()
            await finish.wait()
            return pull_request([])
        with patch('main.GitHubService.fetch',side_effect=fetch):
            first = asyncio.create_task(self.client.post('/api/reviews/analyze',json={'url':URL}))
            await started.wait()
            second = await self.client.post('/api/reviews/analyze',json={'url':URL})
            self.assertEqual(second.status_code,429)
            finish.set()
            result = await first
        self.assertEqual(result.status_code,422)
        self.assertEqual(len(result.json()['detail']['skipped_files']),0)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_provider_failure_releases_guard(self):
        with patch('main.GitHubService.fetch',new_callable=AsyncMock,return_value=pull_request()), \
             patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock,side_effect=AnalysisError(504,'Analysis timed out.')):
            response = await self.client.post('/api/reviews/analyze',json={'url':URL})
        self.assertEqual(response.status_code,504)
        self.assertFalse(main.analysis_guard.lock.locked())


if __name__ == '__main__':
    unittest.main()
