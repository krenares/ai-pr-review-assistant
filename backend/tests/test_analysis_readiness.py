"""Read-only readiness with synthetic environment values; no provider or DB calls."""
import os
import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
import httpx
import main
from review_common import AnalysisGuard
from auth_support import sign_in


class ReadinessTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start(); self.addCleanup(self.environment.stop)
        self.guard = AnalysisGuard()
        self.guard_patch = patch.object(main, 'analysis_guard', self.guard)
        self.guard_patch.start(); self.addCleanup(self.guard_patch.stop)
        sign_in(self)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test')
        self.addAsyncCleanup(self.client.aclose)

    def configure(self, enabled='true', credential='synthetic-test-value'):
        for prefix in ['OPENAI', 'ANTHROPIC', 'GEMINI']:
            os.environ[prefix+'_ANALYSIS_ENABLED'] = enabled
            os.environ[prefix+'_API_KEY'] = credential

    async def read(self):
        response = await self.client.get('/api/analysis-readiness')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        data = response.json()
        self.assertEqual(data['generation_verified'], False)
        self.assertEqual(data['scope'], 'local_configuration_and_guard')
        self.assertNotIn('synthetic-test-value', response.text)
        for row in data['providers']:
            self.assertEqual(set(row), {'provider', 'enabled', 'credential_present', 'can_initiate', 'status', 'retry_after_seconds'})
        return data['providers']

    async def test_defaults_disabled_without_credentials(self):
        rows = await self.read()
        self.assertEqual([r['provider'] for r in rows], ['openai', 'claude', 'gemini'])
        self.assertTrue(all(not r['enabled'] and not r['credential_present'] and not r['can_initiate'] and r['status']=='disabled' for r in rows))

    async def test_disabled_even_when_credentials_present(self):
        self.configure(enabled='false')
        self.assertTrue(all(r['status']=='disabled' and r['credential_present'] and not r['can_initiate'] for r in await self.read()))

    async def test_enabled_missing_or_whitespace_credentials(self):
        for value in ['', '   ']:
            self.configure(credential=value)
            self.assertTrue(all(r['status']=='missing_credentials' and not r['can_initiate'] and not r['credential_present'] for r in await self.read()))

    async def test_local_ready_is_not_generation_verification_and_consumes_nothing(self):
        self.configure()
        original=self.guard.last_started
        with patch.object(self.guard,'acquire',side_effect=AssertionError('No reservations')), \
             patch.object(main.get_model_catalog(), 'get', new_callable=AsyncMock) as catalog, \
             patch.object(main.GitHubService, 'fetch', new_callable=AsyncMock) as github, \
             patch.object(main.OpenAIReviewService,'analyze',new_callable=AsyncMock) as ai, \
             patch.object(main,'get_review_store',side_effect=AssertionError('No storage')):
            self.assertTrue(all(r['can_initiate'] and r['status']=='ready' for r in await self.read()))
            catalog.assert_not_awaited();github.assert_not_awaited();ai.assert_not_awaited()
        self.assertEqual(self.guard.last_started,original)
        self.assertFalse(self.guard.lock.locked())

    async def test_busy_and_cooldown_are_shared_without_consuming_guard(self):
        self.configure()
        self.guard.lock.acquire()
        try: self.assertTrue(all(r['status']=='busy' for r in await self.read()))
        finally: self.guard.lock.release()
        self.guard.last_started=time.monotonic()-5.2
        started=self.guard.last_started
        self.assertTrue(all(r['status']=='cooldown' and 1 <= r['retry_after_seconds'] <= 10 and not r['can_initiate'] for r in await self.read()))
        self.assertEqual(self.guard.last_started,started)
        self.guard.last_started=time.monotonic()-16
        self.assertTrue(all(r['status']=='ready' for r in await self.read()))

    async def test_invalid_limits_retry_or_enabled_flag_fail_closed_without_values(self):
        self.configure()
        for name, value in [('OPENAI_MAX_RETRIES','1'), ('OPENAI_TIMEOUT_SECONDS','private-invalid-value'), ('OPENAI_ANALYSIS_ENABLED','private-invalid-value')]:
            with patch.dict(os.environ,{name:value}):
                rows=await self.read()
                self.assertEqual(rows[0]['status'],'unavailable');self.assertFalse(rows[0]['can_initiate'])
                self.assertTrue(rows[1]['can_initiate'])
                self.assertNotIn('private-invalid-value',str(rows))

    async def test_endpoint_is_get_only_and_ignores_untrusted_query_as_no_configuration(self):
        self.assertEqual((await self.client.post('/api/analysis-readiness')).status_code,405)
        await self.client.get('/api/analysis-readiness?enabled=true&provider=unknown&model=unapproved')
        self.assertTrue(all(not r['can_initiate'] for r in await self.read()))
