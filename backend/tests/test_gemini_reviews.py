"""Real Google SDK parsing over mocked HTTP; no live providers or PostgreSQL."""

import asyncio
from contextlib import contextmanager
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import httpx2
from google import genai
from google.genai import errors, types
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database import DatabaseError
from gemini_review_service import GeminiReviewService, GeminiSettings
import main
from models import Finding, Review, ReviewedFile
from review_common import AnalysisError, AnalysisGuard, INSTRUCTIONS, prepare_input
from review_schemas import ModelReview
from review_persistence_service import ReviewPersistenceService
from test_review_persistence import storage_fixture, pull_request, result, URL
from auth_support import sign_in
from auth_support import Owned


FINDING = dict(file_path='app.py',severity='High',category='Bug',title='Synthetic finding',
               explanation='Synthetic explanation.',recommended_fix='Synthetic fix.',diff_line=4)


def settings(**overrides):
    return GeminiSettings(enabled=True,api_key='mock-only-never-real',**overrides)


def response(findings=None, **overrides):
    return dict(candidates=[{'content':{'role':'model','parts':[{'text':json.dumps({
        'summary':'Synthetic review.', 'findings':[FINDING] if findings is None else findings})}]},
        'finishReason':'STOP','index':0}], modelVersion='gemini-3.6-flash-001',
        usageMetadata={'promptTokenCount':100,'candidatesTokenCount':50,'totalTokenCount':150}) | overrides


class GeminiServiceTests(unittest.IsolatedAsyncioTestCase):
    async def run_provider(self,data,status=200,config=None):
        return await GeminiReviewService(config or settings(),httpx2.MockTransport(
            lambda request:httpx2.Response(status,json=data))).analyze(pull_request())

    async def test_structured_findings_and_request_controls(self):
        calls=[]
        def respond(request):
            calls.append(request)
            self.assertEqual(str(request.url),'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent')
            body=json.loads(request.content)
            self.assertEqual(body['systemInstruction']['parts'][0]['text'],INSTRUCTIONS)
            config=body['generationConfig']
            self.assertEqual(config['maxOutputTokens'],3000)
            thinking=config['thinkingConfig']
            self.assertEqual(thinking.get('thinkingLevel',thinking.get('thinking_level')),'LOW')
            self.assertNotIn('thinkingBudget',config['thinkingConfig'])
            self.assertNotIn('thinking_budget',config['thinkingConfig'])
            self.assertEqual(config['candidateCount'],1)
            self.assertEqual(config['responseMimeType'],'application/json')
            self.assertNotIn('responseSchema',config)
            self.assertEqual(config['responseJsonSchema'],ModelReview.model_json_schema())
            self.assertNotIn('tools',body)
            content=json.loads(body['contents'][0]['parts'][0]['text'])
            self.assertEqual(set(content),{'repository','number','files'})
            self.assertEqual(len(content['files']),1)
            return httpx2.Response(200,json=response())
        review=await GeminiReviewService(settings(),httpx2.MockTransport(respond)).analyze(pull_request())
        self.assertEqual(len(calls),1)
        self.assertEqual(review.findings[0].recommended_fix,'Synthetic fix.')
        self.assertEqual(review.model,'gemini-3.6-flash-001')
        self.assertEqual(review.usage.total_tokens,150)
        self.assertIn('Developer verification',review.disclaimer)

    async def test_zero_findings(self):
        self.assertEqual((await self.run_provider(response(findings=[]))).findings,[])

    async def test_low_thinking_complete_json_preserves_reasoning_usage(self):
        review=await self.run_provider(response(usageMetadata={'promptTokenCount':379,
            'candidatesTokenCount':250,'thoughtsTokenCount':128,'totalTokenCount':757}))
        self.assertEqual(len(review.findings),1)
        self.assertEqual((review.usage.input_tokens,review.usage.output_tokens,review.usage.total_tokens),(379,378,757))

    async def test_max_tokens_rejects_both_complete_looking_and_truncated_json(self):
        for text_output in (json.dumps({'summary':'Partial review','findings':[]}),'{"summary":"unfinished'):
            calls=[]
            def respond(request):
                calls.append(request)
                return httpx2.Response(200,json=response(candidates=[{'content':{'parts':[{'text':text_output}]},
                    'finishReason':'MAX_TOKENS'}],usageMetadata={'promptTokenCount':379,
                    'thoughtsTokenCount':1344,'candidatesTokenCount':139,'totalTokenCount':1862}))
            with self.assertRaises(AnalysisError) as error:
                await GeminiReviewService(settings(),httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code,502)
            self.assertEqual(len(calls),1)

    async def test_automatic_continuation_cannot_issue_another_paid_hop(self):
        calls=[]
        def respond(request):
            calls.append(request)
            return httpx2.Response(200,json=response(candidates=[{'content':{'parts':[{'text':'{}'}]},
                'finishReason':'CONTINUATION','continuationToken':'c3ludGhldGlj'}]))
        with self.assertRaises(AnalysisError) as error:
            await GeminiReviewService(settings(),httpx2.MockTransport(respond)).analyze(pull_request())
        self.assertEqual(error.exception.status_code,502)
        self.assertEqual(len(calls),1)

    async def test_incomplete_json_is_rejected_even_with_stop_reason(self):
        for text_output in ('{"summary":"unfinished',json.dumps({'summary':'Missing findings'})):
            with self.assertRaises(AnalysisError) as error:
                await self.run_provider(response(candidates=[{'content':{'parts':[{'text':text_output}]},'finishReason':'STOP'}]))
            self.assertEqual(error.exception.status_code,502)

    async def test_legacy_schema_rejection_is_avoided_by_native_json_schema(self):
        # A simulated rejection matching the reported legacy Schema field problem.
        # This validates request construction, not the cause of the prior live 400.
        calls=[]
        def mock_server(request):
            config=json.loads(request.content)['generationConfig']
            calls.append(config)
            if 'responseSchema' in config:
                self.assertIs(config['responseSchema']['additional_properties'],False)
                return httpx2.Response(400,json={'error':{'code':400,'status':'INVALID_ARGUMENT',
                    'message':'Unknown name additional_properties in legacy response_schema'}})
            schema=config['responseJsonSchema']
            self.assertIs(schema['additionalProperties'],False)
            self.assertIs(schema['$defs']['ReviewFinding']['additionalProperties'],False)
            self.assertEqual(schema['properties']['findings']['items']['$ref'],'#/$defs/ReviewFinding')
            self.assertIn({'type':'null'},schema['$defs']['ReviewFinding']['properties']['diff_line']['anyOf'])
            return httpx2.Response(200,json=response())
        with httpx2.Client(trust_env=False) as sync_http:
            async with httpx2.AsyncClient(transport=httpx2.MockTransport(mock_server),trust_env=False) as async_http:
                client=genai.Client(api_key='mock-only-never-real',vertexai=False,enterprise=False,
                    http_options=types.HttpOptions(base_url='https://generativelanguage.googleapis.com',api_version='v1beta',
                        retry_options=types.HttpRetryOptions(attempts=1),httpx_client=sync_http,httpx_async_client=async_http))
                try:
                    async with client.aio as provider:
                        with self.assertRaises(errors.ClientError) as error:
                            await provider.models.generate_content(model='gemini-3.6-flash',contents='Synthetic fixture',
                                config=types.GenerateContentConfig(response_mime_type='application/json',response_schema=ModelReview))
                    self.assertEqual(error.exception.code,400)
                finally:
                    client.close()
        result=await GeminiReviewService(settings(),httpx2.MockTransport(mock_server)).analyze(pull_request())
        self.assertEqual(len(result.findings),1)
        self.assertEqual(len(calls),2)

    async def test_local_validation_still_enforces_constraints_ignored_by_google(self):
        for summary,findings in [('',[]),('x'*4001,[]),('Valid',[FINDING | {'title':''}]),
                                ('Valid',[FINDING | {'explanation':'x'*2001}]),
                                ('Valid',[FINDING | {'unexpected':'extra'}]),
                                ('Valid',[FINDING]*21),('Valid',[FINDING | {'diff_line':0}])]:
            data=response(candidates=[{'content':{'parts':[{'text':json.dumps({'summary':summary,'findings':findings})}]},'finishReason':'STOP'}])
            with self.subTest(kind='invalid local constraint'),self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code,502)
        result=await self.run_provider(response(findings=[FINDING | {'diff_line':None}]))
        self.assertIsNone(result.findings[0].diff_line)

    async def test_invalid_structured_responses(self):
        for data in (response(candidates=[{'content':{'parts':[{'text':'not JSON'}]},'finishReason':'STOP'}]),
                     response(findings=[FINDING | {'severity':'Unknown'}]), response(modelVersion=None),
                     response(candidates=[])):
            with self.subTest(kind='invalid'),self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code,502)

    async def test_blocked_incomplete_and_tool_results_are_rejected(self):
        for data in (response(promptFeedback={'blockReason':'SAFETY'}),
                     response(candidates=[{'content':{'parts':[{'text':'{}'}]},'finishReason':'MAX_TOKENS'}]),
                     response(candidates=[{'content':{'parts':[{'functionCall':{'name':'unrequested','args':{}}}]},'finishReason':'STOP'}])):
            with self.assertRaises(AnalysisError) as error:
                await self.run_provider(data)
            self.assertEqual(error.exception.status_code,502)

    async def test_unspecified_block_reason_is_not_a_refusal(self):
        review=await self.run_provider(response(promptFeedback={'blockReason':'BLOCKED_REASON_UNSPECIFIED'}))
        self.assertEqual(len(review.findings),1)

    async def test_token_usage_includes_thinking_but_does_not_double_count_cache(self):
        review=await self.run_provider(response(usageMetadata={'promptTokenCount':100,'cachedContentTokenCount':30,
            'candidatesTokenCount':40,'thoughtsTokenCount':10,'totalTokenCount':150}))
        self.assertEqual((review.usage.input_tokens,review.usage.output_tokens,review.usage.total_tokens),(100,50,150))
        self.assertIsNone((await self.run_provider(response(usageMetadata=None))).usage)
        self.assertIsNone((await self.run_provider(response(usageMetadata={'promptTokenCount':100}))).usage)
        with self.assertRaises(AnalysisError):
            await self.run_provider(response(usageMetadata={'promptTokenCount':-1,'candidatesTokenCount':50}))

    async def test_output_is_filtered_to_changed_files_and_reliable_lines(self):
        review=await self.run_provider(response(findings=[FINDING | {'file_path':'outside.py'},FINDING | {'diff_line':999}]))
        self.assertEqual(len(review.findings),1)
        self.assertIsNone(review.findings[0].diff_line)
        self.assertTrue(review.coverage.partial)

    async def test_sensitive_output_is_withheld(self):
        data=response(findings=[FINDING | {'explanation':'mock-only-never-real'}])
        with self.assertRaises(AnalysisError) as error:
            await self.run_provider(data)
        self.assertEqual(error.exception.status_code,502)
        self.assertNotIn('mock-only-never-real',str(error.exception))

    async def test_api_failures_rate_limits_and_quota_are_sanitized_without_retries(self):
        for status,expected in ((400,503),(401,503),(403,503),(404,502),(408,504),(429,429),(500,502),(503,502),(504,504)):
            calls=[]
            def respond(request):
                calls.append(request)
                return httpx2.Response(status,json={'error':{'code':status,'message':'private-provider-diagnostic','status':'RESOURCE_EXHAUSTED' if status==429 else 'UNKNOWN'}})
            with self.subTest(status=status),self.assertRaises(AnalysisError) as error:
                await GeminiReviewService(settings(),httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code,expected)
            self.assertEqual(len(calls),1)
            self.assertNotIn('private-provider-diagnostic',str(error.exception))

    async def test_timeouts_connections_and_total_deadline(self):
        for exception,expected in ((httpx2.ReadTimeout,504),(httpx2.ConnectError,502)):
            def respond(request):
                raise exception('private-network-diagnostic',request=request)
            with self.assertRaises(AnalysisError) as error:
                await GeminiReviewService(settings(),httpx2.MockTransport(respond)).analyze(pull_request())
            self.assertEqual(error.exception.status_code,expected)
        async def slow(request):
            await asyncio.sleep(0.1)
            return httpx2.Response(200,json=response())
        with self.assertRaises(AnalysisError) as error:
            await GeminiReviewService(settings(timeout_seconds=0.01),httpx2.MockTransport(slow)).analyze(pull_request())
        self.assertEqual(error.exception.status_code,504)

    async def test_disabled_missing_key_and_empty_patches_make_no_request(self):
        empty=pull_request().model_copy(update={'files':[]})
        for config,pr in ((GeminiSettings(),pull_request()),(GeminiSettings(enabled=True),pull_request()),(settings(),empty)):
            with self.assertRaises(AnalysisError):
                await GeminiReviewService(config,httpx2.MockTransport(lambda request:self.fail('No provider request allowed'))).analyze(pr)

    def test_default_settings_and_limit_validation(self):
        config=GeminiSettings()
        self.assertFalse(config.enabled)
        self.assertEqual((config.model,config.max_files,config.max_diff_characters,config.max_output_tokens,config.timeout_seconds,config.max_retries),
                         ('gemini-3.6-flash',2,5000,3000,30,0))
        self.assertNotIn('mock-only-never-real',str(settings()))
        for changes in ({'max_files':11},{'max_diff_characters':30001},{'max_output_tokens':4001},{'timeout_seconds':61},{'max_retries':1},{'model':'https://external.example'}):
            with self.assertRaises(ValidationError):settings(**changes)
        with patch.dict(os.environ,{'GEMINI_MODEL':'custom-gemini-model','GEMINI_ANALYSIS_ENABLED':'false'}):
            self.assertEqual(GeminiSettings.from_environment().model,'custom-gemini-model')
        with patch.dict(os.environ,{'GEMINI_MAX_OUTPUT_TOKENS':'1500'}):
            self.assertEqual(GeminiSettings.from_environment().max_output_tokens,1500)

    def test_shared_file_and_character_limits(self):
        pr=pull_request()
        pr.files=[pr.files[0].model_copy(update={'filename':f'app{i}.py','patch':'@@ -1 +1 @@\n-old\n'+'+new\n'*2000}) for i in range(4)]
        selected,coverage=prepare_input(pr,settings())
        self.assertLessEqual(len(selected),2)
        self.assertLessEqual(coverage.diff_characters,5000)
        self.assertTrue(coverage.partial)


class GeminiPersistenceTests(unittest.TestCase):
    def setUp(self): self.engine,self.store=storage_fixture(self)

    def test_gemini_round_trip_and_rollback_without_a_migration(self):
        self.store.check_ready('Gemini')
        with self.engine.connect() as connection:
            transaction=connection.begin()
            @contextmanager
            def sessions():
                with Session(bind=connection,join_transaction_mode='rollback_only') as session:yield session
            store=Owned(ReviewPersistenceService(sessions))
            try:
                for findings in (True,False):
                    review=result(findings=findings).model_copy(update={'model':'gemini-3.6-flash-001'})
                    review_id=store.save(URL,pull_request(),review,provider='Gemini')
                    saved=store.get(review_id)
                    self.assertEqual(saved.provider,'Gemini')
                    self.assertEqual(saved.model_identifier,'gemini-3.6-flash-001')
                    self.assertEqual(len(saved.findings),int(findings))
                    self.assertEqual((saved.input_tokens,saved.output_tokens),(10,5))
                    self.assertEqual(len(saved.reviewed_files),2)
                    self.assertEqual(next(f for f in saved.reviewed_files if not f.analyzed).skip_reason,'Binary file.')
            finally:transaction.rollback()
            for model in (Review,Finding,ReviewedFile):
                self.assertEqual(connection.scalar(select(func.count()).select_from(model)),0)

    def test_persistence_error_rolls_back_parent_and_children(self):
        invalid=result()
        invalid.findings[0].explanation=' '
        with self.assertRaises(DatabaseError):self.store.save(URL,pull_request(),invalid,provider='Gemini')
        self.assertEqual(self.store.list().total,0)


class GeminiEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_analyze=GeminiReviewService.analyze
        self.engine,self.store=storage_fixture(self)
        main.app.dependency_overrides[main.get_review_store]=lambda:self.store
        self.addCleanup(main.app.dependency_overrides.pop,main.get_review_store,None)
        for manager in (patch.dict(os.environ,{'GEMINI_ANALYSIS_ENABLED':'true','GEMINI_API_KEY':'mock-only-never-real'}),
                        patch('main.analysis_guard',AnalysisGuard(cooldown_seconds=0))):
            manager.start();self.addCleanup(manager.stop)
        self.managers=[patch('main.GitHubService.fetch',new_callable=AsyncMock,return_value=pull_request()),
            patch('main.GeminiReviewService.analyze',new_callable=AsyncMock,return_value=result().model_copy(update={'model':'gemini-3.6-flash-001'})),
            patch('main.ClaudeReviewService.analyze',new_callable=AsyncMock),patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock)]
        self.fetch,self.gemini,self.claude,self.openai=[manager.start() for manager in self.managers]
        for manager in self.managers:self.addCleanup(manager.stop)
        sign_in(self)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test')

    async def asyncTearDown(self):await self.client.aclose()

    async def test_gemini_dispatch_saves_only_selected_provider(self):
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json(),self.gemini.return_value.model_dump())
        detail=(await self.client.get(response.headers['Location'])).json()
        self.assertEqual(detail['provider'],'Gemini')
        self.assertEqual(detail['model_identifier'],'gemini-3.6-flash-001')
        self.gemini.assert_awaited_once();self.claude.assert_not_awaited();self.openai.assert_not_awaited()

    async def test_disabled_gemini_never_falls_back(self):
        with patch.dict(os.environ,{'GEMINI_ANALYSIS_ENABLED':'false'}):
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response.status_code,503)
        self.fetch.assert_not_awaited();self.gemini.assert_not_awaited();self.claude.assert_not_awaited();self.openai.assert_not_awaited()

    async def test_database_preflight_failure_never_calls_provider(self):
        with patch.object(self.store,'check_ready',side_effect=DatabaseError('private-database-diagnostic')):
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response.status_code,503)
        self.assertIn('No Gemini request was made',response.text)
        self.assertNotIn('private-database-diagnostic',response.text)
        self.gemini.assert_not_awaited()
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_provider_failure_releases_guard_without_saving(self):
        self.gemini.side_effect=AnalysisError(429,'Gemini quota exhausted.')
        response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response.status_code,429)
        self.assertEqual(self.store.list().total,0)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_max_tokens_from_sdk_never_creates_a_saved_review(self):
        calls=[]
        def respond(request):
            calls.append(request)
            return httpx2.Response(200,json=response(candidates=[{'content':{'parts':[{'text':'{"summary":"unfinished'}]},
                'finishReason':'MAX_TOKENS'}]))
        async def analyze(pr):
            return await self.original_analyze(GeminiReviewService(settings(),httpx2.MockTransport(respond)),pr)
        self.gemini.side_effect=analyze
        response_result=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response_result.status_code,502)
        self.assertEqual(self.store.list().total,0)
        self.assertEqual(len(calls),1)
        self.assertFalse(main.analysis_guard.lock.locked())
        self.openai.assert_not_awaited();self.claude.assert_not_awaited()

    async def test_storage_failure_after_provider_returns_safe_error(self):
        with patch.object(self.store,'save',side_effect=DatabaseError('private-database-diagnostic')):
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
        self.assertEqual(response.status_code,503)
        self.assertIn('another API charge',response.text)
        self.assertNotIn('private-database-diagnostic',response.text)
        self.assertFalse(main.analysis_guard.lock.locked())

    async def test_shared_guard_blocks_overlap(self):
        main.analysis_guard.acquire()
        try:
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':'gemini'})
            self.assertEqual(response.status_code,429)
            self.fetch.assert_not_awaited();self.gemini.assert_not_awaited()
        finally:main.analysis_guard.release()
