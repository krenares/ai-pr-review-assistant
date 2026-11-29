"""Mocked metadata/generation and disposable SQLite only; never real providers."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from importlib.util import spec_from_file_location, module_from_spec
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import httpx
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text

import main
from model_catalog import ModelCatalog, compatible, APPROVED
from model_selection_schemas import SelectedReviewRequest, SelectedReviewResponse
from selected_review_adapter import selected_response
from review_common import AnalysisError, AnalysisGuard
from review_comparison_service import ReviewComparisonService
from test_review_persistence import storage_fixture, result, pull_request, URL
from database import DatabaseError
from auth_support import sign_in
from auth_support import Owned

MODELS={'openai':'gpt-6.2-sol','claude':'claude-opus-5','gemini':'gemini-3.8-flash'}
def metadata(provider, models):
    if provider=='gemini':return {'models':[{'name':'models/'+m,'supportedGenerationMethods':['generateContent']} for m in models]}
    return {'data':[{'id':m} for m in models], 'has_more':False}
ENV={'OPENAI_API_KEY':'mock-catalog-only','ANTHROPIC_API_KEY':'mock-catalog-only','GEMINI_API_KEY':'mock-catalog-only',
     'OPENAI_MODEL':'gpt-6-luna','ANTHROPIC_MODEL':'claude-haiku-5-5','GEMINI_MODEL':'gemini-3.6-flash'}

class CatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manager=patch.dict(os.environ,ENV);manager.start();self.addCleanup(manager.stop)
    async def test_only_reviewed_listed_models_and_safe_gets(self):
        calls=[]
        def handle(request):
            calls.append(request)
            self.assertEqual(request.method,'GET')
            self.assertEqual(request.url.host,'api.openai.com')
            self.assertNotIn('mock-catalog-only',str(request.url))
            return httpx.Response(200,json=metadata('openai',['gpt-6-luna','gpt-6.2-sol','tts-1','arbitrary-model']))
        catalog=ModelCatalog(httpx.MockTransport(handle))
        first=await catalog.get('openai');second=await catalog.get('openai')
        self.assertEqual(len(calls),1)
        self.assertEqual({m.id for m in first.models},{'gpt-6-luna','gpt-6.2-sol','arbitrary-model'})
        self.assertEqual([m.id for m in first.models if m.selectable],['gpt-6-luna','gpt-6.2-sol'])
        self.assertEqual(first.status,'discovered');self.assertEqual(first,second)
        first.models.clear()
        self.assertEqual(len((await catalog.get('openai')).models),3)
    async def test_pagination_and_claude_capability_rejection(self):
        calls=[]
        def handle(request):
            calls.append(request)
            if 'after_id' not in request.url.params:
                return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5'}],'has_more':True,'last_id':'cursor-1'})
            self.assertEqual(request.url.params['after_id'],'cursor-1')
            return httpx.Response(200,json={'data':[
                {'id':'claude-opus-5','capabilities':{'structured_outputs':{'supported':True},'thinking':{'types':{'disabled':{'supported':True}}}}},
                {'id':'claude-sonnet-5','capabilities':{'structured_outputs':{'supported':True},'thinking':{'types':{'disabled':{'supported':False}}}}},
                {'id':'claude-sonnet-5-5'}],'has_more':False})
        value=await ModelCatalog(httpx.MockTransport(handle)).get('claude')
        self.assertEqual([m.id for m in value.models if m.selectable],['claude-haiku-5-5','claude-opus-5'])
        self.assertEqual(len(calls),2)
    async def test_gemini_generation_method_pagination_and_limits(self):
        calls=[]
        def handle(request):
            calls.append(request);self.assertEqual(request.headers['x-goog-api-key'],'mock-catalog-only')
            if 'pageToken' not in request.url.params:
                return httpx.Response(200,json={'models':[{'name':'models/gemini-3.6-flash','supportedGenerationMethods':['generateContent']}],'nextPageToken':'next'})
            return httpx.Response(200,json={'models':[
                {'name':'models/gemini-3.8-flash','supportedGenerationMethods':['embedContent']},
                {'name':'models/gemini-3.5-flash-lite','supportedGenerationMethods':['generateContent'],'outputTokenLimit':64}]})
        value=await ModelCatalog(httpx.MockTransport(handle)).get('gemini')
        self.assertEqual([m.id for m in value.models if m.selectable],['gemini-3.6-flash']);self.assertEqual(len(calls),2)
    async def test_missing_credentials_has_no_network(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':''}):
            value=await ModelCatalog(httpx.MockTransport(lambda r:self.fail('No request'))).get('openai')
        self.assertEqual(value.status,'missing_credentials');self.assertEqual(value.models[0].availability,'unverified')
    async def test_provider_failures_are_sanitized_cached_fallbacks(self):
        for status in [401,403,429,500]:
            calls=[]
            catalog=ModelCatalog(httpx.MockTransport(lambda r:(calls.append(r) or httpx.Response(status,json={'error':'sensitive-provider-detail'}))))
            value=await catalog.get('openai');await catalog.get('openai')
            self.assertEqual(len(calls),1);self.assertEqual(value.status,'fallback')
            self.assertEqual([m.id for m in value.models],['gpt-6-luna'])
            self.assertNotIn('sensitive-provider-detail',value.model_dump_json())
    async def test_timeout_and_malformed_listing_safe(self):
        for handler in [lambda r:(_ for _ in ()).throw(httpx.ReadTimeout('private-detail')),
                        lambda r:httpx.Response(200,json={'data':'wrong'}),
                        lambda r:httpx.Response(200,content=b'x'*1_000_001)]:
            value=await ModelCatalog(httpx.MockTransport(handler)).get('openai')
            self.assertEqual(value.status,'fallback')
    async def test_empty_listing_does_not_substitute_or_claim_default_available(self):
        catalog=ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[]})))
        value=await catalog.get('openai')
        self.assertEqual(value.status,'empty');self.assertIsNone(value.default_model)
        self.assertFalse(value.models[0].selectable)
        with self.assertRaises(AnalysisError):await catalog.resolve('openai','gpt-6-luna','gpt-6-luna')
    async def test_expiry_and_credentials_invalidate_cache(self):
        clock=[0];calls=[]
        catalog=ModelCatalog(httpx.MockTransport(lambda r:(calls.append(r) or httpx.Response(200,json=metadata('openai',['gpt-6-luna'])))),lambda:clock[0])
        await catalog.get('openai');clock[0]=301;await catalog.get('openai')
        with patch.dict(os.environ,{'OPENAI_API_KEY':'different-mock-only'}):await catalog.get('openai')
        self.assertEqual(len(calls),3)
    async def test_concurrent_discovery_single_fetch(self):
        calls=[]
        async def handle(request):
            calls.append(request);await asyncio.sleep(0)
            return httpx.Response(200,json=metadata('openai',['gpt-6-luna']))
        catalog=ModelCatalog(httpx.MockTransport(handle))
        await asyncio.gather(catalog.get('openai'),catalog.get('openai'))
        self.assertEqual(len(calls),1)
    async def test_pagination_loop_fails_closed(self):
        catalog=ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'id':'claude-opus-5'}],'has_more':True,'last_id':'repeat'})))
        value=await catalog.get('claude')
        self.assertEqual(value.status,'partial');self.assertFalse(value.discovery_complete)
        self.assertEqual({x.id for x in value.models},{'claude-haiku-5-5','claude-opus-5'})
    async def test_invalid_server_default_and_arbitrary_ids_never_approved(self):
        with patch.dict(os.environ,{'OPENAI_MODEL':'unreviewed-default'}):
            value=await ModelCatalog().get('openai');self.assertEqual(value.status,'configuration_error')
        catalog=ModelCatalog(httpx.MockTransport(lambda r:self.fail('No network')))
        for name in ['gpt-audio','gemini-3.8-flash','https://example.com/model','unknown']:
            with self.assertRaises(AnalysisError):await catalog.resolve('openai',name,'gpt-6-luna')
    def test_deprecated_retired_and_incompatible_profiles(self):
        for extra in [{'deprecated':True},{'lifecycle':'retired'},{'deprecated_at':'2026-01-01'},{'retires_at':'2020-01-01T00:00:00Z'}]:
            self.assertIsNone(compatible('openai',{'id':'gpt-6-luna',**extra}))
        self.assertIsNone(compatible('gemini',{'name':'models/gemini-3.6-flash'}))

class SelectionEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine,self.store=storage_fixture(self)
        self.stack=[]
        for manager in [patch.dict(os.environ,{**ENV,'OPENAI_ANALYSIS_ENABLED':'true','ANTHROPIC_ANALYSIS_ENABLED':'true','GEMINI_ANALYSIS_ENABLED':'true'}),
                        patch('main.analysis_guard',AnalysisGuard(cooldown_seconds=0)),
                        patch('main.GitHubService.fetch',new_callable=AsyncMock,return_value=pull_request())]:
            manager.start();self.addCleanup(manager.stop)
        self.catalog=ModelCatalog(httpx.MockTransport(lambda request:httpx.Response(200,json=metadata(
            'gemini' if request.url.host=='generativelanguage.googleapis.com' else 'claude' if request.url.host=='api.anthropic.com' else 'openai',
            ['gpt-6-luna','gpt-6.2-sol','claude-haiku-5-5','claude-opus-5','gemini-3.6-flash','gemini-3.8-flash']))))
        main.app.dependency_overrides[main.get_review_store]=lambda:self.store
        main.app.dependency_overrides[main.get_model_catalog]=lambda:self.catalog
        self.addCleanup(main.app.dependency_overrides.pop,main.get_review_store,None)
        self.addCleanup(main.app.dependency_overrides.pop,main.get_model_catalog,None)
        sign_in(self)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test')
    async def asyncTearDown(self):await self.client.aclose()
    async def test_model_catalog_get_never_generates(self):
        with patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock) as generation:
            response=await self.client.get('/api/models?provider=openai')
        self.assertEqual(response.status_code,200);generation.assert_not_awaited()
        self.assertNotIn('mock-catalog-only',response.text)
        self.assertEqual((await self.client.get('/api/models?provider=unknown')).status_code,422)
    async def test_three_provider_selections_dispatch_and_persist_actual_and_requested(self):
        for provider,cls in [('openai','OpenAIReviewService'),('claude','ClaudeReviewService'),('gemini','GeminiReviewService')]:
            model=MODELS[provider];actual=model+('-001' if provider=='gemini' else '-2026-11-23')
            instance=SimpleNamespace(analyze=AsyncMock(return_value=result().model_copy(update={'model':actual})))
            with patch.object(main,cls,return_value=instance) as factory:
                response=await self.client.post('/api/reviews/analyze',json={'url':URL,'provider':provider,'model':model})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(factory.call_args.args[0].model,model)
            self.assertEqual(factory.call_args.args[0].max_retries,0)
            self.assertEqual(response.json()['requested_model'],model);self.assertEqual(response.json()['model'],actual)
            saved=(await self.client.get(response.headers['Location'])).json()
            self.assertEqual(saved['requested_model_identifier'],model);self.assertEqual(saved['model_identifier'],actual)
            history=(await self.client.get('/api/reviews')).json()
            self.assertEqual(history['items'][0]['requested_model_identifier'],model)
    async def test_unsupported_model_no_upstream_or_db(self):
        with patch('main.GitHubService.fetch',new_callable=AsyncMock) as fetch,patch.object(self.store,'check_ready') as ready:
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'model':'unapproved-id'})
        self.assertEqual(response.status_code,422);fetch.assert_not_awaited();ready.assert_not_called()
    async def test_disabled_flag_blocks_discovery_and_generation(self):
        with patch.dict(os.environ,{'OPENAI_ANALYSIS_ENABLED':'false'}),patch.object(self.catalog,'get',new_callable=AsyncMock) as get,patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock) as generate:
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'model':'gpt-6.2-sol'})
        self.assertEqual(response.status_code,503);get.assert_not_awaited();generate.assert_not_awaited()
    async def test_returned_model_mismatch_no_substitution_or_persistence(self):
        with patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock,return_value=result().model_copy(update={'model':'gpt-6-luna'})):
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'model':'gpt-6.2-sol'})
        self.assertEqual(response.status_code,502);self.assertEqual(self.store.list().total,0)
    async def test_pending_migration_blocks_generation_but_preserves_history(self):
        rid=self.store.save(URL,pull_request(),result())
        with self.engine.begin() as connection:connection.execute(text('ALTER TABLE reviews DROP COLUMN requested_model_identifier'))
        page=await self.client.get('/api/reviews');self.assertEqual(page.status_code,200)
        self.assertIsNone(page.json()['items'][0]['requested_model_identifier'])
        self.assertEqual((await self.client.get('/api/reviews/'+str(rid))).status_code,200)
        compared=Owned(ReviewComparisonService(self.store.sessions)).compare(__import__('comparison_schemas').ComparisonQuery(repository='example/project',pr_number=42))
        self.assertIsNone(compared.providers[0].review.requested_model_identifier)
        with patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock) as generate:
            response=await self.client.post('/api/reviews/analyze',json={'url':URL,'model':'gpt-6.2-sol'})
        self.assertEqual(response.status_code,503);generate.assert_not_awaited()

class IdentityMigrationTests(unittest.TestCase):
    def test_existing_records_remain_unknown_and_new_requests_distinct(self):
        engine,store=storage_fixture(self)
        old=store.save(URL,pull_request(),result())
        new=store.save(URL,pull_request(),result().model_copy(update={'model':'gpt-6.2-sol-2026-11-23'}),requested_model_identifier='gpt-6.2-sol')
        self.assertIsNone(store.get(old).requested_model_identifier)
        self.assertEqual(store.get(new).requested_model_identifier,'gpt-6.2-sol')
        self.assertEqual(store.get(new).model_identifier,'gpt-6.2-sol-2026-11-23')
    def test_additive_migration_on_disposable_sqlite_preserves_record(self):
        engine,store=storage_fixture(self);rid=store.save(URL,pull_request(),result())
        path=Path(__file__).parents[1]/'alembic/versions/0004_review_model_selection.py'
        spec=spec_from_file_location('identity_migration',path);module=module_from_spec(spec);spec.loader.exec_module(module)
        with engine.begin() as connection:
            connection.execute(text('ALTER TABLE reviews DROP COLUMN requested_model_identifier'))
            with Operations.context(MigrationContext.configure(connection)):module.upgrade()
            self.assertIn('requested_model_identifier',{c['name'] for c in inspect(connection).get_columns('reviews')})
        self.assertIsNone(store.get(rid).requested_model_identifier)
    def test_offline_postgresql_sql_requires_no_live_database(self):
        output=StringIO();config=Config(str(Path(__file__).parents[1]/'alembic.ini'),output_buffer=output)
        with patch('database.get_engine',side_effect=AssertionError('No live database')):
            command.upgrade(config,'0003_static_analysis:0004_review_model_selection',sql=True)
        sql=output.getvalue();self.assertIn('ADD COLUMN requested_model_identifier',sql)
        for forbidden in ['UPDATE reviews','DELETE FROM','DROP TABLE','postgresql://']:self.assertNotIn(forbidden,sql)

class SelectedNativeTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_alternate_models_use_existing_sdk_structured_output_and_limits(self):
        import httpx2
        from test_openai_reviews import settings as openai_settings, provider_response
        from test_claude_reviews import settings as claude_settings, response as claude_response
        from test_gemini_reviews import settings as gemini_settings, response as gemini_response
        from openai_review_service import OpenAIReviewService
        from claude_review_service import ClaudeReviewService
        from gemini_review_service import GeminiReviewService
        cases = [(provider,model) for provider,names in APPROVED.items() for model in names]
        for provider,model in cases:
            settings,service,payload = {
                'openai':(openai_settings,OpenAIReviewService,dict(provider_response(),model=model)),
                'claude':(claude_settings,ClaudeReviewService,claude_response(model=model)),
                'gemini':(gemini_settings,GeminiReviewService,gemini_response(modelVersion=model)),
            }[provider]
            calls=[];config=settings(model=model)
            def handle(request):
                calls.append(request);body=json.loads(request.content)
                if provider=='gemini':
                    self.assertIn(model,request.url.path)
                    self.assertEqual(body['generationConfig']['maxOutputTokens'],config.max_output_tokens)
                    self.assertIn('responseJsonSchema',body['generationConfig'])
                    self.assertEqual(body['generationConfig']['thinkingConfig'].get('thinkingLevel',body['generationConfig']['thinkingConfig'].get('thinking_level')),'LOW')
                else:
                    self.assertEqual(body['model'],model)
                    self.assertEqual(body['max_output_tokens' if provider=='openai' else 'max_tokens'],config.max_output_tokens)
                    self.assertIn('format',body['text'] if provider=='openai' else body['output_config'])
                    if provider=='claude':self.assertEqual(body['thinking'],{'type':'disabled'})
                    if provider=='openai':
                        self.assertNotIn('temperature',body)
                        if model=='gpt-6-luna':self.assertEqual(body['reasoning'],{'effort':'low'})
                        else:self.assertNotIn('reasoning',body)
                return httpx2.Response(200,json=payload)
            response=await service(config,httpx2.MockTransport(handle)).analyze(pull_request())
            selected=selected_response(response,model,explicit=True)
            self.assertEqual(selected.requested_model,model)
            self.assertEqual(len(calls),1);self.assertEqual(config.max_retries,0)

class AdditionalSelectionGuards(unittest.IsolatedAsyncioTestCase):
    async def test_known_unavailable_legacy_default_is_rejected_without_new_probe(self):
        with patch.dict(os.environ,ENV):
            calls=[]
            catalog=ModelCatalog(httpx.MockTransport(lambda r:(calls.append(r) or httpx.Response(200,json={'data':[]}))))
            await catalog.get('openai')
            with self.assertRaises(AnalysisError):await catalog.resolve('openai',None,'gpt-6-luna')
            self.assertEqual(len(calls),1)
    async def test_unapproved_model_rejected_even_while_live_analysis_disabled(self):
        with patch.dict(os.environ,{'OPENAI_ANALYSIS_ENABLED':'false'}):
            sign_in(self)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
                response=await client.post('/api/reviews/analyze',json={'url':URL,'model':'unapproved-model'})
                self.assertEqual(response.status_code,422)
                response=await client.post('/api/reviews/analyze',json={'url':URL,'model':'gpt-6-luna','max_retries':5})
                self.assertEqual(response.status_code,422)

class FullCatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manager=patch.dict(os.environ,ENV);manager.start();self.addCleanup(manager.stop)

    async def test_more_than_five_pages_are_discovered_and_cached(self):
        for provider in ['claude','gemini']:
            calls=[]
            def handle(request):
                calls.append(request)
                cursor='after_id' if provider=='claude' else 'pageToken'
                page=int(request.url.params.get(cursor,'0'))
                item={'id':f'claude-unreviewed-{page}'} if provider=='claude' else {'name':f'models/gemini-unreviewed-{page}','supportedGenerationMethods':['generateContent']}
                body={'data':[item],'has_more':page<6,'last_id':str(page+1)} if provider=='claude' else {'models':[item],**({'nextPageToken':str(page+1)} if page<6 else {})}
                return httpx.Response(200,json=body)
            catalog=ModelCatalog(httpx.MockTransport(handle));value=await catalog.get(provider);await catalog.get(provider)
            self.assertEqual(len(calls),7);self.assertEqual(value.discovered_count,7)
            self.assertEqual(value.pages_fetched,7);self.assertTrue(value.discovery_complete)
            self.assertFalse(any(m.selectable for m in value.models))
            self.assertEqual({m.compatibility for m in value.models if m.availability=='listed'},{'requires_adapter'})

    async def test_openai_unpaginated_large_catalog_keeps_all_ids(self):
        names=['gpt-6-luna','gpt-4.1','gpt-5-mini','gpt-5.2','gpt-6.2-astra','ft:gpt-custom:org:name','org/model']+[f'unknown-{i}' for i in range(600)]
        catalog=ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json=metadata('openai',names))))
        value=await catalog.get('openai')
        self.assertEqual(value.discovered_count,len(names));self.assertTrue(value.discovery_complete)
        self.assertEqual(sum(m.selectable for m in value.models),3)
        for name in ['ft:gpt-custom:org:name','org/model']:
            with self.assertRaises(AnalysisError): await catalog.resolve('openai',name,'gpt-6-luna')

    async def test_page_failure_keeps_prior_models_and_reports_partial(self):
        calls=[]
        def handle(request):
            calls.append(request)
            if len(calls)>1:return httpx.Response(403,json={'error':'private-details'})
            return httpx.Response(200,json={'data':[{'id':'claude-sonnet-5'}],'has_more':True,'last_id':'next'})
        value=await ModelCatalog(httpx.MockTransport(handle)).get('claude')
        self.assertEqual(value.status,'partial');self.assertFalse(value.discovery_complete)
        self.assertEqual(value.discovered_count,1);self.assertNotIn('private-details',value.model_dump_json())
        self.assertTrue(next(m for m in value.models if m.id=='claude-sonnet-5').selectable)
        self.assertEqual(next(m for m in value.models if m.is_default).availability,'unverified')

    async def test_page_and_model_limits_report_incomplete_not_empty(self):
        from model_catalog import MAX_PAGES
        def handle(request):
            n=int(request.url.params.get('pageToken','0'))
            return httpx.Response(200,json={'models':[{'name':f'models/unknown-{n}'}],'nextPageToken':str(n+1)})
        value=await ModelCatalog(httpx.MockTransport(handle)).get('gemini')
        self.assertEqual(value.pages_fetched,MAX_PAGES);self.assertEqual(value.status,'partial')
        with patch('model_catalog.MAX_MODELS',2):
            value=await ModelCatalog(httpx.MockTransport(handle)).get('gemini')
        self.assertEqual(value.discovered_count,2);self.assertFalse(value.discovery_complete)

    async def test_malformed_or_conflicting_page_does_not_enable_models(self):
        for bad in [[{'id':'gpt-6.2-sol'},None],[{'id':'gpt-6.2-sol'},{'id':'gpt-6.2-sol','deprecated':True}]]:
            value=await ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':bad})) ).get('openai')
            self.assertEqual(value.status,'fallback');self.assertNotIn('gpt-6.2-sol',[m.id for m in value.models])

    async def test_deduplicates_identical_ids_and_reports_invalid_ids(self):
        value=await ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'id':'gpt-4.1'},{'id':'gpt-4.1'},{'id':'bad\nidentifier'}]}))).get('openai')
        self.assertEqual(value.discovered_count,1);self.assertEqual(value.omitted_invalid_ids,1)
        self.assertEqual(value.status,'partial');self.assertNotIn('bad',value.model_dump_json())

    def test_classifications_and_parameter_mismatches_are_explicit(self):
        from model_catalog import classification, APPROVED
        examples=[('openai',{'id':'tts-1'},'incompatible'),('openai',{'id':'brand-new'},'unknown'),
            ('openai',{'id':'gpt-unreviewed'},'requires_adapter'),('openai',{'id':'gpt-4.1','shutdown_date':'2020-01-01'},'incompatible'),
            ('claude',{'id':'claude-sonnet-5-5'},'requires_adapter'),('claude',{'id':'claude-opus-5-5'},'requires_adapter'),
            ('gemini',{'name':'models/gemini-2.5-flash','supportedGenerationMethods':['generateContent']},'incompatible'),
            ('gemini',{'name':'models/embedding-model','supportedGenerationMethods':['embedContent']},'incompatible')]
        for provider,model,expected in examples:self.assertEqual(classification(provider,model)[0],expected)
        for provider,names in APPROVED.items():
            for name in names:
                model=metadata(provider,[name])['models' if provider=='gemini' else 'data'][0]
                from model_catalog_policy import static_exclusion
                self.assertEqual(classification(provider,model)[0],'incompatible' if static_exclusion(provider,name) else 'supported',name)

    async def test_disabled_models_remain_visible_but_server_rejects_selection(self):
        catalog=ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'id':'gpt-4.1','deprecated':True},{'id':'gpt-new'}]})))
        value=await catalog.get('openai');self.assertEqual(value.discovered_count,2)
        for name in ['gpt-4.1','gpt-new']:
            with self.assertRaises(AnalysisError): await catalog.resolve('openai',name,'gpt-6-luna')

    async def test_conflicting_later_page_disables_previous_id(self):
        def handle(request):
            if 'after_id' not in request.url.params:
                return httpx.Response(200,json={'data':[{'id':'claude-opus-5'}],'has_more':True,'last_id':'next'})
            return httpx.Response(200,json={'data':[{'id':'claude-opus-5','deprecated':True}],'has_more':False})
        catalog=ModelCatalog(httpx.MockTransport(handle));value=await catalog.get('claude')
        self.assertEqual(value.status,'partial')
        self.assertFalse(next(m for m in value.models if m.id=='claude-opus-5').selectable)
        with self.assertRaises(AnalysisError):await catalog.resolve('claude','claude-opus-5','claude-haiku-5-5')

    def test_known_deprecated_model_does_not_require_lifecycle_metadata(self):
        from model_catalog import classification
        for name in ['claude-sonnet-4-5','claude-sonnet-4-5-20250929']:
            self.assertEqual(classification('claude',{'id':name})[0],'incompatible')

    async def test_partial_listing_does_not_allow_known_bad_legacy_default(self):
        def handle(request):
            if 'after_id' not in request.url.params:
                return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5','deprecated':True}],'has_more':True,'last_id':'next'})
            return httpx.Response(429)
        catalog=ModelCatalog(httpx.MockTransport(handle));await catalog.get('claude')
        with self.assertRaises(AnalysisError):await catalog.resolve('claude',None,'claude-haiku-5-5')

class CatalogVisibilityPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manager=patch.dict(os.environ,ENV);manager.start();self.addCleanup(manager.stop)

    async def listing(self, provider, items):
        body={'models':items} if provider=='gemini' else {'data':items,'has_more':False}
        return await ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json=body))).get(provider)

    async def test_documented_obsolete_aliases_and_snapshots_hidden_for_each_provider(self):
        from model_catalog_policy import EXCLUSIONS
        for provider in ['openai','claude','gemini']:
            names=sorted({name for rule in EXCLUSIONS if rule.provider==provider for name in rule.identifiers})
            items=metadata(provider,names)['models' if provider=='gemini' else 'data']
            value=await self.listing(provider,items)
            self.assertEqual(value.discovered_count,len(names));self.assertEqual(value.hidden_count,len(names))
            self.assertFalse(any(m.availability=='listed' for m in value.models))
            self.assertEqual(value.status,'empty');self.assertTrue(value.discovery_complete)

    async def test_active_economical_and_older_supported_models_are_not_inferred_obsolete(self):
        examples={'openai':['gpt-6-luna','gpt-5-mini','gpt-0-future'],
            'claude':['claude-haiku-5-5','claude-opus-4-5'],
            'gemini':['gemini-3.5-flash-lite','gemini-2.5-flash-lite','gemini-3.1-pro-preview']}
        for provider,names in examples.items():
            items=metadata(provider,names)['models' if provider=='gemini' else 'data']
            for model in items:model.update({'lifecycle':'active','created':1,'release_date':'1999-01-01'})
            value=await self.listing(provider,items)
            self.assertTrue(set(names).issubset({m.id for m in value.models}));self.assertEqual(value.hidden_count,0)
            self.assertTrue(all(not m.selectable for m in value.models if m.id in {'gpt-0-future','gemini-2.5-flash-lite'}))

    async def test_provider_lifecycle_flags_override_recommendations_and_profiles(self):
        for extra in [{'deprecated':True},{'deprecated_at':'2026-01-01'}, {'lifecycle':'deprecated'},
                      {'lifecycle':'retired'},{'lifecycle':'legacy'},{'shutdown_date':'2020-01-01'}]:
            value=await self.listing('openai',[{'id':'gpt-6-luna',**extra}])
            self.assertFalse(value.models);self.assertIsNone(value.default_model);self.assertEqual(value.hidden_count,1)

    async def test_unknown_lifecycle_and_retirement_schedule_not_falsely_hidden(self):
        for extra in [{'lifecycle':'suspended-unknown'},{'retires_at':'2020-01-01T00:00:00Z'},{'shutdown_date':'malformed'}]:
            value=await self.listing('openai',[{'id':'gpt-6-luna',**extra}])
            self.assertEqual(value.hidden_count,0);self.assertEqual(len(value.models),1)
            self.assertFalse(value.models[0].selectable);self.assertEqual(value.models[0].compatibility,'unknown')

    async def test_recommended_first_and_default_does_not_silently_change(self):
        names=['gpt-6.1-sol','gpt-5-mini','gpt-6.2-astra','gpt-6.2-sol','gpt-6-luna','gpt-new']
        value=await self.listing('openai',[{'id':name} for name in names])
        self.assertEqual([m.id for m in value.models[:3]],['gpt-6-luna','gpt-6.2-sol','gpt-6.2-astra'])
        self.assertTrue(all(m.recommended for m in value.models[:3]));self.assertFalse(any(m.recommended for m in value.models[3:]))
        self.assertEqual(value.default_model,'gpt-6-luna')
        value=await self.listing('gemini',metadata('gemini',['gemini-3.8-flash','gemini-3.6-flash'])['models'])
        self.assertEqual(value.models[0].id,'gemini-3.8-flash');self.assertEqual(value.default_model,'gemini-3.6-flash')

    async def test_hidden_static_and_dynamic_models_reject_manual_and_legacy_requests(self):
        from model_catalog import validate_model_choice
        for provider,name in [('openai','gpt-4.1'),('openai','gpt-5.2'),('claude','claude-sonnet-4-5'),('gemini','gemini-3-pro-preview')]:
            with self.assertRaises(AnalysisError):validate_model_choice(provider,name)
        catalog=ModelCatalog(httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'id':'gpt-6-luna','lifecycle':'legacy'}]})))
        await catalog.get('openai')
        for selected in ['gpt-6-luna',None]:
            with self.assertRaises(AnalysisError):await catalog.resolve('openai',selected,'gpt-6-luna')

    async def test_obsolete_configured_default_cannot_reappear_as_unverified_fallback(self):
        with patch.dict(os.environ,{'OPENAI_MODEL':'gpt-4.1'}):
            value=await ModelCatalog(httpx.MockTransport(lambda r:self.fail('No discovery for invalid configuration'))).get('openai')
        self.assertEqual(value.status,'configuration_error');self.assertFalse(value.models)

    async def test_pagination_counts_hidden_records_without_losing_later_active_models(self):
        calls=[]
        def handle(request):
            calls.append(request)
            if 'after_id' not in request.url.params:
                return httpx.Response(200,json={'data':[{'id':'claude-sonnet-4-5'}],'has_more':True,'last_id':'old'})
            return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5'}],'has_more':False})
        catalog=ModelCatalog(httpx.MockTransport(handle));value=await catalog.get('claude');await catalog.get('claude')
        self.assertEqual(value.pages_fetched,2);self.assertEqual(value.hidden_count,1);self.assertEqual(value.discovered_count,2)
        self.assertEqual([m.id for m in value.models],['claude-haiku-5-5']);self.assertEqual(len(calls),2)
        self.assertNotIn('exclusion',value.model_dump_json())

    async def test_incompatible_output_modalities_hidden_but_text_input_images_not_hidden(self):
        value=await self.listing('openai',[{'id':'gpt-6-luna','input_modalities':['text','image']},{'id':'tts-1'},{'id':'text-embedding-3-small'}])
        self.assertEqual(value.hidden_count,2);self.assertEqual([m.id for m in value.models],['gpt-6-luna'])
        value=await self.listing('gemini',[{'name':'models/gemini-3.1-flash-image','supportedGenerationMethods':['generateContent']},
            {'name':'models/embed-new','supportedGenerationMethods':['embedContent']}])
        self.assertEqual(value.hidden_count,2)

    async def test_crafted_excluded_request_rejected_before_discovery_or_generation(self):
        with patch.dict(os.environ,{'OPENAI_ANALYSIS_ENABLED':'false'}),patch('main.OpenAIReviewService.analyze',new_callable=AsyncMock) as generate:
            sign_in(self)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
                response=await client.post('/api/reviews/analyze',json={'url':URL,'model':'gpt-4.1'})
        self.assertEqual(response.status_code,422);generate.assert_not_awaited()

    async def test_discovery_failure_cannot_resurrect_a_hidden_default(self):
        calls=[];clock=[0]
        def handle(request):
            calls.append(request)
            return httpx.Response(200,json={'data':[{'id':'gpt-6-luna','lifecycle':'deprecated'}]}) if len(calls)==1 else httpx.Response(503)
        catalog=ModelCatalog(httpx.MockTransport(handle),lambda:clock[0])
        await catalog.get('openai');clock[0]=301
        for selected in [None,'gpt-6-luna']:
            with self.assertRaises(AnalysisError):await catalog.resolve('openai',selected,'gpt-6-luna')
        value=await catalog.get('openai');self.assertFalse(value.models);self.assertIsNone(value.default_model)

    async def test_partial_listing_cannot_resurrect_previously_hidden_default(self):
        calls=[];clock=[0]
        def handle(request):
            calls.append(request)
            if len(calls)==1:return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5','lifecycle':'deprecated'}],'has_more':False})
            if 'after_id' not in request.url.params:return httpx.Response(200,json={'data':[{'id':'claude-opus-5'}],'has_more':True,'last_id':'next'})
            return httpx.Response(503)
        catalog=ModelCatalog(httpx.MockTransport(handle),lambda:clock[0]);await catalog.get('claude');clock[0]=301
        value=await catalog.get('claude')
        self.assertEqual(value.status,'partial');self.assertNotIn('claude-haiku-5-5',[m.id for m in value.models])
        self.assertIsNone(value.default_model)

    async def test_explicit_active_listing_can_clear_a_dynamic_default_restriction(self):
        calls=[];clock=[0]
        def handle(request):
            calls.append(request)
            return httpx.Response(200,json={'data':[{'id':'gpt-6-luna','lifecycle':'deprecated' if len(calls)==1 else 'active'}]})
        catalog=ModelCatalog(httpx.MockTransport(handle),lambda:clock[0]);await catalog.get('openai');clock[0]=301
        value=await catalog.get('openai');self.assertEqual(value.default_model,'gpt-6-luna')
        self.assertEqual(await catalog.resolve('openai','gpt-6-luna','gpt-6-luna'),'gpt-6-luna')

class AnthropicModelContractTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manager=patch.dict(os.environ,ENV);manager.start();self.addCleanup(manager.stop)

    async def test_bare_lifecycle_reproduces_400_but_bracketed_catalog_request_succeeds(self):
        calls=[]
        def handle(request):
            calls.append(request)
            if 'lifecycle' in request.url.params or request.url.params.get_list('lifecycle[]')!=['active','deprecated','retired']:
                return httpx.Response(400,json={'error':{'message':'Invalid lifecycle array'}})
            self.assertEqual(request.method,'GET');self.assertEqual(request.url.path,'/v1/models')
            self.assertEqual(request.headers['anthropic-version'],'2026-10-21')
            self.assertEqual(request.headers['Authorization'],'Bearer mock-catalog-only')
            self.assertNotIn('mock-catalog-only',str(request.url))
            return httpx.Response(200,json=metadata('claude',['claude-haiku-5-5']))
        transport=httpx.MockTransport(handle)
        async with httpx.AsyncClient(transport=transport) as client:
            old=await client.get('https://api.anthropic.com/v1/models',params={'limit':100,'lifecycle':['active','deprecated','retired']})
        self.assertEqual(old.status_code,400)
        catalog=ModelCatalog(transport);value=await catalog.get('claude');await catalog.get('claude')
        self.assertEqual(value.status,'discovered');self.assertEqual(len(calls),2)
        self.assertTrue(value.models[0].selectable)

    async def test_catalog_array_serialization_matches_installed_official_sdk(self):
        from urllib.parse import parse_qs
        import httpx2
        from anthropic import AsyncAnthropic
        sdk_requests=[];catalog_requests=[]
        def sdk_handle(request):
            sdk_requests.append(request)
            return httpx2.Response(200,json={'data':[],'has_more':False,'first_id':None,'last_id':None})
        async with AsyncAnthropic(api_key='mock-catalog-only',max_retries=0,timeout=5,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(sdk_handle),trust_env=False,follow_redirects=False)) as sdk:
            await sdk.models.list(limit=100,lifecycle=['active','deprecated','retired'])
        def catalog_handle(request):
            catalog_requests.append(request)
            return httpx.Response(200,json={'data':[],'has_more':False})
        await ModelCatalog(httpx.MockTransport(catalog_handle)).get('claude')
        self.assertEqual(len(sdk_requests),1);self.assertEqual(len(catalog_requests),1)
        sdk_request=sdk_requests[0];catalog_request=catalog_requests[0]
        self.assertEqual(parse_qs(str(sdk_request.url).split('?')[1]),parse_qs(str(catalog_request.url).split('?')[1]))
        for name in ['Authorization','anthropic-version']:
            self.assertEqual(sdk_request.headers[name],catalog_request.headers[name])

    async def test_bracketed_filters_preserved_across_pages_with_lifecycle_and_compatibility(self):
        calls=[]
        def handle(request):
            calls.append(request)
            self.assertNotIn('lifecycle',request.url.params)
            self.assertEqual(request.url.params.get_list('lifecycle[]'),['active','deprecated','retired'])
            self.assertEqual(request.url.params['limit'],'100')
            if len(calls)==1:
                return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5'},
                    {'id':'claude-sonnet-4-5','lifecycle':'retired'}],'has_more':True,'last_id':'next'})
            self.assertEqual(request.url.params['after_id'],'next')
            return httpx.Response(200,json=metadata('claude',['claude-opus-5','claude-sonnet-5-5']))
        value=await ModelCatalog(httpx.MockTransport(handle)).get('claude')
        self.assertEqual(value.discovered_count,4);self.assertEqual(value.hidden_count,1)
        self.assertEqual(len(value.models),3);self.assertEqual(sum(m.selectable for m in value.models),2)
        self.assertTrue(value.discovery_complete);self.assertEqual(value.pages_fetched,2)
        self.assertFalse(next(m for m in value.models if m.id=='claude-sonnet-5-5').selectable)

    async def test_later_page_failure_preserves_partial_catalog_without_retry(self):
        calls=[]
        def handle(request):
            calls.append(request)
            self.assertEqual(request.url.params.get_list('lifecycle[]'),['active','deprecated','retired'])
            if len(calls)==1:return httpx.Response(200,json={'data':[{'id':'claude-haiku-5-5'}],'has_more':True,'last_id':'next'})
            return httpx.Response(429,json={'error':{'message':'private-provider-detail'}})
        catalog=ModelCatalog(httpx.MockTransport(handle));value=await catalog.get('claude');await catalog.get('claude')
        self.assertEqual(len(calls),2);self.assertEqual(value.status,'partial');self.assertFalse(value.discovery_complete)
        self.assertEqual(value.pages_fetched,1);self.assertEqual(value.discovered_count,1)
        self.assertNotIn('private-provider-detail',value.model_dump_json())
        with self.assertRaises(AnalysisError):await catalog.resolve('claude','claude-opus-5','claude-haiku-5-5')
        self.assertEqual(len(calls),2)

    def test_current_reasoning_models_remain_visible_but_require_correct_adapter(self):
        from model_catalog import classification,CLAUDE_ADAPTER_GAPS
        from model_catalog_policy import exclusion_reason
        for name in CLAUDE_ADAPTER_GAPS:
            item={'id':name,'lifecycle':'active','capabilities':{'structured_outputs':{'supported':True},
                'thinking':{'types':{'adaptive':{'supported':True},'disabled':{'supported':False}}}}}
            self.assertIsNone(exclusion_reason('claude',name,item))
            state,reason=classification('claude',item)
            self.assertEqual(state,'requires_adapter');self.assertIn('thinking adapter',reason)
            # Listing metadata alone must never enable an unimplemented profile.
            item['capabilities']['thinking']['types']['disabled']['supported']=True
            self.assertEqual(classification('claude',item)[0],'requires_adapter')
        for capabilities in [
            {'structured_outputs':{'supported':False},'thinking':{'types':{'disabled':{'supported':True}}}},
            {'structured_outputs':{'supported':True},'thinking':{'types':{'disabled':{'supported':False}}}},
        ]:
            self.assertEqual(classification('claude',{'id':'claude-haiku-5-5','capabilities':capabilities})[0],'requires_adapter')
