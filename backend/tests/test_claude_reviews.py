"""Claude SDK transport and persistence tests; no real provider or DB access."""

import asyncio
from contextlib import contextmanager
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from alembic import command
from alembic.config import Config
import httpx
import httpx2
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from claude_review_service import ClaudeReviewService, ClaudeSettings
from database import DatabaseError
import main
from models import Finding, Review, ReviewedFile
from review_common import AnalysisError, AnalysisGuard, INSTRUCTIONS, prepare_input
from review_persistence_service import ReviewPersistenceService
from test_review_persistence import storage_fixture, pull_request, result, URL
from auth_support import sign_in
from auth_support import Owned


FINDING = dict(file_path='app.py', severity='High', category='Bug', title='Synthetic defect',
               explanation='Synthetic explanation.', recommended_fix='Synthetic fix.', diff_line=4)


def settings(**overrides):
    return ClaudeSettings(enabled=True, api_key='mock-only-never-real', **overrides)


def response(findings=None, **overrides):
    return dict(id='msg_mock', type='message', role='assistant', model='claude-haiku-5-5',
                content=[{'type':'text', 'text':json.dumps({'summary':'Synthetic review.', 'findings':[FINDING] if findings is None else findings})}],
                stop_reason='end_turn', stop_sequence=None, usage={'input_tokens':100, 'output_tokens':50}) | overrides


class ClaudeServiceTests(unittest.IsolatedAsyncioTestCase):
    async def run_provider(self, data, status=200, config=None):
        return await ClaudeReviewService(config or settings(), httpx2.MockTransport(
            lambda request: httpx2.Response(status, json=data))).analyze(pull_request())

    async def test_structured_findings_and_request_boundaries(self):
        calls = []
        def respond(request):
            calls.append(request)
            self.assertEqual(str(request.url), 'https://api.anthropic.com/v1/messages')
            body = json.loads(request.content)
            self.assertEqual(body['model'], 'claude-haiku-5-5')
            self.assertEqual(body['max_tokens'], 1500)
            self.assertEqual(body['system'], INSTRUCTIONS)
            self.assertEqual(body['output_config']['format']['type'], 'json_schema')
            self.assertNotIn('tools', body)
            payload = json.loads(body['messages'][0]['content'])
            self.assertEqual(set(payload), {'repository','number','files'})
            self.assertEqual(len(payload['files']), 1)
            return httpx2.Response(200, json=response())
        review = await ClaudeReviewService(settings(), httpx2.MockTransport(respond)).analyze(pull_request())
        self.assertEqual(len(calls), 1)
        self.assertEqual(review.findings[0].recommended_fix, 'Synthetic fix.')
        self.assertEqual(review.usage.total_tokens, 150)
        self.assertEqual(review.model, 'claude-haiku-5-5')
        self.assertIn('Developer verification', review.disclaimer)

    async def test_empty_findings(self):
        review = await self.run_provider(response(findings=[]))
        self.assertEqual(review.findings, [])

    async def test_invalid_structured_output(self):
        for data in (response(content=[{'type':'text','text':'not json'}]),
                     response(findings=[FINDING | {'severity':'Unknown'}]),
                     response(content=[{'type':'text','text':json.dumps({'summary':'missing findings'})}])):
            with self.subTest(kind='invalid'), self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code, 502)

    async def test_incomplete_and_refused_outputs(self):
        for reason in ('max_tokens','refusal','tool_use','pause_turn'):
            with self.subTest(reason=reason), self.assertRaises(AnalysisError) as error:
                await self.run_provider(response(stop_reason=reason))
            self.assertEqual(error.exception.status_code, 502)

    async def test_untrusted_output_is_filtered(self):
        review = await self.run_provider(response(findings=[FINDING | {'file_path':'outside.py'}, FINDING | {'diff_line':999}]))
        self.assertEqual(len(review.findings), 1)
        self.assertIsNone(review.findings[0].diff_line)
        self.assertTrue(review.coverage.partial)

    async def test_credential_like_output_is_withheld(self):
        with self.assertRaises(AnalysisError) as error:
            await self.run_provider(response(content=[{'type':'text','text':json.dumps({'summary':'mock-only-never-real','findings':[]})}]))
        self.assertEqual(error.exception.status_code, 502)
        self.assertNotIn('mock-only-never-real', str(error.exception))

    async def test_token_usage_with_cache_and_missing_usage(self):
        review = await self.run_provider(response(usage={'input_tokens':10,'output_tokens':5,'cache_creation_input_tokens':20,'cache_read_input_tokens':30}))
        self.assertEqual((review.usage.input_tokens, review.usage.output_tokens, review.usage.total_tokens), (60, 5, 65))
        self.assertIsNone((await self.run_provider(response(usage=None))).usage)
        with self.assertRaises(AnalysisError):
            await self.run_provider(response(usage={'input_tokens':-1,'output_tokens':5}))
        with self.assertRaises(AnalysisError):
            await self.run_provider(response(usage={'input_tokens':10,'output_tokens':5,'cache_read_input_tokens':-1}))

    async def test_provider_failures_are_sanitized_and_not_retried(self):
        for status, expected in ((400,503),(401,503),(403,503),(404,502),(429,429),(500,502),(529,502)):
            calls=[]
            def respond(request):
                calls.append(request)
                return httpx2.Response(status, json={'type':'error','error':{'type':'api_error','message':'private-provider-diagnostic'}})
            with self.subTest(status=status), self.assertRaises(AnalysisError) as error:
                await ClaudeReviewService(settings(), httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code, expected)
            self.assertNotIn('private-provider-diagnostic', str(error.exception))
            self.assertEqual(len(calls), 1)

    async def test_timeout_connection_and_total_deadline(self):
        for exception, expected in ((httpx2.ReadTimeout,504),(httpx2.ConnectError,502)):
            def respond(request):
                raise exception('private-network-diagnostic', request=request)
            with self.assertRaises(AnalysisError) as error:
                await ClaudeReviewService(settings(), httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code, expected)
            self.assertNotIn('private-network-diagnostic', str(error.exception))
        async def slow(request):
            await asyncio.sleep(0.1)
            return httpx2.Response(200, json=response())
        with self.assertRaises(AnalysisError) as error:
            await ClaudeReviewService(settings(timeout_seconds=0.01), httpx2.MockTransport(slow)).analyze(pull_request())
        self.assertEqual(error.exception.status_code, 504)

    async def test_disabled_missing_key_and_unsuitable_patches_never_call(self):
        empty = pull_request().model_copy(update={'files':[]})
        for config, pr in ((ClaudeSettings(),pull_request()),(ClaudeSettings(enabled=True),pull_request()),(settings(),empty)):
            with self.assertRaises(AnalysisError):
                await ClaudeReviewService(config, httpx2.MockTransport(lambda request: self.fail('No provider call allowed'))).analyze(pr)

    def test_config_defaults_limits_and_redaction(self):
        config=ClaudeSettings()
        self.assertFalse(config.enabled)
        self.assertEqual(config.model,'claude-haiku-5-5')
        self.assertEqual((config.max_files,config.max_diff_characters,config.max_output_tokens,config.timeout_seconds,config.max_retries),(2,5000,1500,30,0))
        self.assertNotIn('mock-only-never-real',str(settings()))
        for overrides in ({'max_files':11},{'max_diff_characters':30001},{'max_output_tokens':4001},{'timeout_seconds':61},{'max_retries':1}):
            with self.assertRaises(ValidationError):
                settings(**overrides)
        with patch.dict(os.environ, {'ANTHROPIC_ANALYSIS_ENABLED':'false','ANTHROPIC_MODEL':'custom-claude-model'}):
            self.assertEqual(ClaudeSettings.from_environment().model,'custom-claude-model')

    def test_shared_input_limits(self):
        pr=pull_request()
        pr.files=[pr.files[0].model_copy(update={'filename':f'app{i}.py', 'patch':'@@ -1 +1 @@\n-old\n' + '+new\n'*2000}) for i in range(4)]
        selected,coverage=prepare_input(pr,settings())
        self.assertLessEqual(len(selected),2)
        self.assertLessEqual(coverage.diff_characters,5000)
        self.assertTrue(coverage.partial)


class ClaudePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.engine,self.store=storage_fixture(self)

    def test_claude_round_trip_and_outer_rollback(self):
        with self.engine.connect() as connection:
            transaction=connection.begin()
            @contextmanager
            def sessions():
                with Session(bind=connection,join_transaction_mode='rollback_only') as session:
                    yield session
            store=Owned(ReviewPersistenceService(sessions))
            try:
                for findings in (True,False):
                    review=result(findings=findings).model_copy(update={'model':'claude-haiku-5-5'})
                    review_id=store.save(URL,pull_request(),review,provider='Anthropic')
                    saved=store.get(review_id)
                    self.assertEqual(saved.provider,'Anthropic')
                    self.assertEqual(saved.model_identifier,'claude-haiku-5-5')
                    self.assertEqual(len(saved.findings),int(findings))
                    self.assertEqual((saved.input_tokens,saved.output_tokens),(10,5))
                    self.assertEqual(len(saved.reviewed_files),2)
                    self.assertEqual(saved.reviewed_files[1].skip_reason,'Binary file.')
            finally:
                transaction.rollback()
            for model in (Review,Finding,ReviewedFile):
                self.assertEqual(connection.scalar(select(func.count()).select_from(model)),0)

    def test_claude_error_rolls_back_all_rows(self):
        invalid=result()
        invalid.findings[0].explanation=' '
        with self.assertRaises(DatabaseError):
            self.store.save(URL,pull_request(),invalid,provider='Anthropic')
        self.assertEqual(self.store.list().total,0)

    def test_ownership_migration_is_required_for_every_provider(self):
        for provider in ('OpenAI','Anthropic','Gemini'):self.store.check_ready(provider)
        for version in ('0001_initial_schema','0002_anthropic_provider','0004_review_model_selection','0005_auth_and_ownership'):
            with self.engine.begin() as connection:
                connection.execute(text('UPDATE alembic_version SET version_num=:v'),{'v':version})
            for provider in ('OpenAI','Anthropic'):
                with self.assertRaises(DatabaseError):self.store.check_ready(provider)

    def test_migration_sql_preserves_existing_provider_values(self):
        buffer=StringIO()
        config=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'),output_buffer=buffer)
        command.upgrade(config,'0001_initial_schema:0002_anthropic_provider',sql=True)
        sql=buffer.getvalue()
        self.assertIn('DROP CONSTRAINT ck_reviews_provider',sql)
        self.assertIn("provider IN ('OpenAI', 'Anthropic', 'Claude', 'Gemini')",sql)
        self.assertNotIn('UPDATE reviews',sql)
        self.assertNotIn('DELETE',sql)


class ClaudeEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine,self.store=storage_fixture(self)
        main.app.dependency_overrides[main.get_review_store]=lambda:self.store
        self.addCleanup(main.app.dependency_overrides.pop,main.get_review_store,None)
        for manager in (patch.dict(os.environ,{'ANTHROPIC_ANALYSIS_ENABLED':'true','ANTHROPIC_API_KEY':'mock-only-never-real','OPENAI_ANALYSIS_ENABLED':'true','OPENAI_API_KEY':'mock-only-never-real'}),
                        patch('main.analysis_guard',AnalysisGuard(cooldown_seconds=0))):
            manager.start()
            self.addCleanup(manager.stop)
        self.fetch=patch('main.GitHubService.fetch',new_callable=AsyncMock,return_value=pull_request())
        self.fetch_mock=self.fetch.start()
        self.addCleanup(self.fetch.stop)
        self.claude=patch('main.ClaudeReviewService.analyze',new_callable=AsyncMock,return_value=result().model_copy(update={'model':'claude-haiku-5-5'}))
        self.claude_mock=self.claude.start()
        self.addCleanup(self.claude.stop)
        self.openai=patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock,return_value=result())
        self.openai_mock=self.openai.start()
        self.addCleanup(self.openai.stop)
        sign_in(self)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_claude_dispatch_and_persisted_history(self):
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'claude'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json(),self.claude_mock.return_value.model_dump())
        saved=(await self.client.get(response.headers['Location'])).json()
        self.assertEqual(saved['provider'],'Anthropic')
        self.assertEqual(saved['model_identifier'],'claude-haiku-5-5')
        self.claude_mock.assert_awaited_once()
        self.openai_mock.assert_not_awaited()

    async def test_default_openai_dispatch_is_backward_compatible(self):
        response=await self.client.post('/api/reviews/analyze',json={'url':URL})
        self.assertEqual(response.status_code,200)
        self.openai_mock.assert_awaited_once()
        self.claude_mock.assert_not_awaited()

    async def test_disabled_claude_never_falls_back(self):
        with patch.dict(os.environ,{'ANTHROPIC_ANALYSIS_ENABLED':'false'}):
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'claude'})
        self.assertEqual(response.status_code,503)
        self.fetch_mock.assert_not_awaited()
        self.claude_mock.assert_not_awaited()
        self.openai_mock.assert_not_awaited()

    async def test_unknown_provider_rejected(self):
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'unsupported'})
        self.assertEqual(response.status_code,422)
        self.fetch_mock.assert_not_awaited()

    async def test_pending_migration_blocks_before_provider_call(self):
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='0001_initial_schema'"))
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'claude'})
        self.assertEqual(response.status_code,503)
        self.claude_mock.assert_not_awaited()
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_provider_failure_preserves_error_and_releases_guard(self):
        self.claude_mock.side_effect=AnalysisError(504,'Claude timed out.')
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'claude'})
        self.assertEqual(response.status_code,504)
        self.assertEqual(self.store.list().total,0)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_both_providers_share_the_concurrency_guard(self):
        started,finish=asyncio.Event(),asyncio.Event()
        async def fetch(url):
            started.set()
            await finish.wait()
            return pull_request()
        self.fetch_mock.side_effect=fetch
        first=asyncio.create_task(self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'claude'}))
        await started.wait()
        second=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'openai'})
        self.assertEqual(second.status_code,429)
        finish.set()
        self.assertEqual((await first).status_code,200)
        self.openai_mock.assert_not_awaited()
