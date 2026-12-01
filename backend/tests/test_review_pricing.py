"""Offline prices, cache partitions, standard billing, and no-retry envelope tests."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
import os
import unittest
from unittest.mock import patch, AsyncMock, Mock
import httpx
import httpx2
import main
from auth_support import sign_in
from review_pricing import CATALOG, PricingError, resolve_price
from priced_transport import StandardReviewTransport
from review_common import AnalysisError

DOCUMENT=json.loads(CATALOG.read_text())
NOW=datetime.fromisoformat(DOCUMENT['checked_at'])+timedelta(seconds=1)

def price(provider,model,doc=None):
    with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':json.dumps(doc or DOCUMENT)}):
        return resolve_price(provider,model,NOW)

class PricingTests(unittest.TestCase):
    def test_every_approved_active_adapter_has_an_exact_price(self):
        from model_catalog import APPROVED
        from model_catalog_policy import static_exclusion
        expected={p+':'+m for p,models in APPROVED.items() for m in models if not static_exclusion(p,m)}
        self.assertEqual(set(DOCUMENT['models']),expected)
        for key in sorted(expected):
            p,m=key.split(':',1)
            with self.subTest(model=m):
                value=price(p,m);self.assertGreater(value.reservation(10000,1500),0)
                self.assertLess(len(json.dumps(value.snapshot())),2000)
                self.assertEqual(value.snapshot()['model'],m)
    def test_verified_standard_rates_and_context_thresholds(self):
        self.assertEqual(price('openai','gpt-6-luna').rates(1000)['input'],Decimal('.10'))
        self.assertEqual(price('openai','gpt-6.2-astra').rates(1000)['output'],Decimal('40'))
        h=price('claude','claude-haiku-5-5')
        self.assertEqual(h.rates(100000)['input'],Decimal('.10'))
        self.assertEqual(h.rates(100001)['input'],Decimal('.50'))
        g=price('gemini','gemini-3.1-pro-preview')
        self.assertEqual(g.rates(200000)['output'],Decimal('12'))
        self.assertEqual(g.rates(200001)['output'],Decimal('18'))
    def test_input_caches_are_replacement_partitions_not_added_twice(self):
        for p,m,expected in [('openai','gpt-6-luna','.000134'),('claude','claude-haiku-5-5','.000129')]:
            with self.subTest(provider=p):
                # 300 ordinary, 400 reads, 200 short writes, 100 long writes, 100 output.
                self.assertEqual(price(p,m).itemized(1000,100,cached_read=400,write_short=200,write_long=100),Decimal(expected))
        self.assertEqual(price('gemini','gemini-3.6-flash').itemized(1000,100,cached_read=400),Decimal('.000855'))
    def test_aggregate_usage_assumes_no_cache_discount_and_combined_thinking(self):
        for p,m in [('openai','gpt-6-luna'),('claude','claude-haiku-5-5'),('gemini','gemini-3.6-flash')]:
            v=price(p,m)
            self.assertGreaterEqual(v.reservation(1000,100),v.itemized(1000,100,cached_read=500))
            self.assertGreater(v.reservation(1000,1000),v.reservation(1000,100))
    def test_announced_date_only_uplifts_reserved_before_possible_cutover(self):
        # Synthetic dates around the real Gemini 3.6 Flash announcement (base .75 -> 1.50).
        expiry=datetime.fromisoformat(DOCUMENT['expires_at'])
        def flash_with_effective(day):
            doc=deepcopy(DOCUMENT)
            doc['models']['gemini:gemini-3.6-flash']['announced']['effective']=day.date().isoformat()
            return price('gemini','gemini-3.6-flash',doc)
        # A cutover date whose earliest possible start (UTC+14) falls inside validity is reserved.
        g=flash_with_effective(expiry)
        self.assertEqual(g.data['tiers'][0]['input'],'.75')
        self.assertEqual(g.rates(1000)['input'],Decimal('1.50'))
        self.assertEqual(g.rates(1000)['output'],Decimal('7.50'))
        # A cutover after the validity window keeps the current base rate.
        self.assertEqual(flash_with_effective(expiry+timedelta(days=2)).rates(1000)['input'],Decimal('.75'))
        self.assertEqual(price('gemini','gemini-3.6-flash').rates(1000)['input'],Decimal('.75'))
        # Carbon's Dec 1, 2026 increase is now the verified base rate.
        self.assertEqual(price('gemini','gemini-4-carbon').rates(1000)['input'],Decimal('4'))
    def test_unknown_alias_or_price_never_infers_a_rate(self):
        for p,m in [('openai','new-unverified'),('openai','GPT-6-LUNA'),('gemini','gemini-3.6-flash-latest'),('claude','claude-opus-4-5-unknown')]:
            with self.subTest(model=m),self.assertRaises(PricingError):price(p,m)
    def test_expired_future_naive_or_long_validity_rejected(self):
        for changes in [dict(expires_at=DOCUMENT['checked_at']),dict(checked_at='2099-01-01T00:00:00+00:00',expires_at='2099-01-02T00:00:00+00:00'),dict(checked_at='2026-11-30T00:00:00'),dict(expires_at='2099-01-01T00:00:00+00:00')]:
            with self.subTest(changes=changes),self.assertRaises(PricingError):price('openai','gpt-6-luna',dict(DOCUMENT,**changes))
        with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':json.dumps(DOCUMENT)}):
            with self.assertRaises(PricingError):resolve_price('openai','gpt-6-luna',datetime.fromisoformat(DOCUMENT['expires_at']))
    def test_presentation_extension_is_bounded_and_self_expiring(self):
        from review_pricing import PRESENTATION_EXPIRY
        def at(checked,expires,now):
            doc=dict(DOCUMENT,checked_at=checked,expires_at=expires)
            with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':json.dumps(doc)}):
                return resolve_price('claude','claude-haiku-5-5',datetime.fromisoformat(now))
        self.assertEqual(PRESENTATION_EXPIRY,datetime(2026,12,3,5,59,tzinfo=timezone.utc))
        # Verified Dec 1, valid through 23:59 CST on Dec 2 (05:59 UTC Dec 3), then blocked.
        ok=('2026-12-01T01:01:00+00:00','2026-12-03T05:59:00+00:00')
        self.assertEqual(at(*ok,'2026-12-02T18:00:00-06:00').reservation(1000,100),at(*ok,'2026-12-01T02:00:00+00:00').reservation(1000,100))
        at(*ok,'2026-12-03T05:58:59+00:00')
        for now in ('2026-12-03T05:59:00+00:00','2026-12-01T01:00:59+00:00'):
            with self.subTest(now=now),self.assertRaises(PricingError):at(*ok,now)
        rejected=[
            ('2026-11-30T21:58:00+00:00','2026-12-03T05:59:00+00:00'),  # more than 56 hours
            ('2026-12-01T01:01:00+00:00','2026-12-03T06:00:00+00:00'),  # one minute past the window
            ('2026-12-03T06:00:00+00:00','2026-12-04T06:01:00+00:00'),  # after the window: 24h again
            ('2027-01-01T00:00:00+00:00','2027-01-03T00:00:00+00:00'),
        ]
        for checked,expires in rejected:
            with self.subTest(checked=checked,expires=expires),self.assertRaises(PricingError):at(checked,expires,checked)
        at('2026-12-03T06:00:00+00:00','2026-12-04T06:00:00+00:00','2026-12-03T07:00:00+00:00')  # normal 24h still works
    def test_malformed_rates_sources_and_unsupported_accounting_fail_closed(self):
        cases=[]
        for k,v in [('input','NaN'),('output','-1'),('cached_read','9999'),('input',1.0)]:
            d=deepcopy(DOCUMENT);d['models']['openai:gpt-6-luna']['tiers'][0][k]=v;cases.append(d)
        for k,v in [('source','https://example.com/prices'),('source','https://developers.openai.com/api/docs/pricing?secret=forbidden'),('max_input',True),('tiers',[]),('secret','forbidden')]:
            d=deepcopy(DOCUMENT);d['models']['openai:gpt-6-luna'][k]=v;cases.append(d)
        cases += [dict(DOCUMENT,schema_version=1),dict(DOCUMENT,billing_mode='unknown'),dict(DOCUMENT,currency='EUR')]
        for d in cases:
            with self.subTest(case=len(str(d))),self.assertRaises(PricingError):price('openai','gpt-6-luna',d)
        for raw in ['{}','[]','null','{','{"schema_version":2,"schema_version":2}']:
            with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':raw}),self.assertRaises(PricingError):resolve_price('openai','gpt-6-luna',NOW)
    def test_unsupported_partitions_and_token_bounds_fail_closed(self):
        p=price('gemini','gemini-3.6-flash')
        for args in [dict(cached_read=1001),dict(write_short=1),dict(write_long=1),dict(cached_read=-1),dict(cached_read=True)]:
            with self.subTest(args=args),self.assertRaises(PricingError):p.itemized(1000,100,**args)
        for i,o in [(250001,100),(1,4001),(-1,1),(True,100),(1,False)]:
            with self.assertRaises(PricingError):p.reservation(i,o)
        with self.assertRaises(PricingError):price('claude','claude-opus-4-5').reservation(200001,100)
    def test_rounding_is_upward_and_catalog_snapshot_is_reproducible(self):
        p=price('openai','gpt-6-luna')
        self.assertEqual(p.reservation(1,1),Decimal('.00000075'))
        self.assertEqual(p.catalog_hash,price('openai','gpt-6-luna').catalog_hash)

MODELS={'openai':'gpt-6-luna','claude':'claude-haiku-5-5','gemini':'gemini-3.6-flash'}
def request_for(provider):
    m=MODELS[provider]
    if provider=='gemini':return httpx2.Request('POST',f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',json={'contents':[],'generationConfig':{'maxOutputTokens':1000}})
    return httpx2.Request('POST',f'https://{ "api.openai.com/v1/responses" if provider=="openai" else "api.anthropic.com/v1/messages"}',json={'model':m,'max_output_tokens' if provider=='openai' else 'max_tokens':1000})
def response_for(provider):
    if provider=='gemini':return {'modelVersion':MODELS[provider],'usageMetadata':{'promptTokenCount':100,'candidatesTokenCount':30,'thoughtsTokenCount':20,'cachedContentTokenCount':10,'totalTokenCount':150}}
    if provider=='claude':return {'model':MODELS[provider],'usage':{'input_tokens':60,'cache_creation_input_tokens':20,'cache_read_input_tokens':20,'output_tokens':50,'cache_creation':{'ephemeral_5m_input_tokens':10,'ephemeral_1h_input_tokens':10}}}
    return {'model':MODELS[provider],'usage':{'input_tokens':100,'output_tokens':50,'total_tokens':150,'input_tokens_details':{'cached_tokens':10},'output_tokens_details':{'reasoning_tokens':20}}}

class BillingEnvelopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fixture=patch('priced_transport.resolve_price',lambda p,m:price(p,m))
        fixture.start();self.addCleanup(fixture.stop)
    async def test_expired_at_dispatch_is_blocked_without_consuming_provider_call(self):
        calls=[]
        def handler(r):calls.append(1);return httpx2.Response(200,json=response_for('openai'))
        t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(handler))
        with patch('priced_transport.resolve_price',side_effect=PricingError()),self.assertRaises(AnalysisError):await t.handle_async_request(request_for('openai'))
        self.assertEqual(calls,[]);await t.aclose()
    async def test_price_changes_after_reservation_never_dispatch(self):
        calls=[]
        def handler(r):calls.append(1);return httpx2.Response(200,json=response_for('openai'))
        t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(handler),expected_hash='different-price-hash')
        with self.assertRaises(AnalysisError):await t.handle_async_request(request_for('openai'))
        self.assertEqual(calls,[]);await t.aclose()
    async def test_installed_sdks_and_partial_results_preserve_combined_usage(self):
        from openai_review_service import OpenAIReviewService
        from claude_review_service import ClaudeReviewService
        from gemini_review_service import GeminiReviewService
        from test_openai_reviews import pull_request,settings as os_,provider_response
        from test_claude_reviews import settings as cs,response as cr
        from test_gemini_reviews import settings as gs,response as gr
        for p,service,settings,response in [('openai',OpenAIReviewService,os_,provider_response()),('claude',ClaudeReviewService,cs,cr()),('gemini',GeminiReviewService,gs,gr(modelVersion=MODELS['gemini']))]:
            response['usageMetadata' if p=='gemini' else 'usage']=response_for(p)['usageMetadata' if p=='gemini' else 'usage']
            # Invalid patch reference becomes a warned Partial result, with valid billing.
            content=(response['output'][0]['content'][0] if p=='openai' else response['content'][0] if p=='claude' else response['candidates'][0]['content']['parts'][0])
            parsed=json.loads(content['text']);parsed['findings'][0]['diff_line']=999;content['text']=json.dumps(parsed)
            seen=[]
            def handler(r):seen.append(json.loads(r.content));return httpx2.Response(200,json=response)
            t=StandardReviewTransport(p,MODELS[p],1000,httpx2.MockTransport(handler))
            result=await service(settings(max_output_tokens=1000),t).analyze(pull_request())
            self.assertEqual(result.model,MODELS[p]);self.assertEqual(result.usage.total_tokens,150)
            self.assertEqual(result.usage.input_tokens,100);self.assertEqual(result.usage.output_tokens,50)
            self.assertTrue(result.coverage.partial);self.assertIsNone(result.findings[0].diff_line)
            self.assertEqual(len(seen),1)
    async def test_compressed_provider_responses_reach_the_sdks_intact(self):
        """Regression: re-wrapped bodies are already decoded, so stale Content-Encoding must not be forwarded.

        Previously a gzip-compressed 200 reply was decoded twice and the SDK reported "OpenAI is unreachable"
        after the provider had already completed (and billed) the request."""
        import gzip, zlib
        from openai_review_service import OpenAIReviewService
        from claude_review_service import ClaudeReviewService
        from gemini_review_service import GeminiReviewService
        from test_openai_reviews import pull_request,settings as os_,provider_response
        from test_claude_reviews import settings as cs,response as cr
        from test_gemini_reviews import settings as gs,response as gr
        encoders={'gzip':gzip.compress,'deflate':zlib.compress}
        for p,service,settings,response in [('openai',OpenAIReviewService,os_,provider_response()),('claude',ClaudeReviewService,cs,cr()),('gemini',GeminiReviewService,gs,gr(modelVersion=MODELS['gemini']))]:
            response['usageMetadata' if p=='gemini' else 'usage']=response_for(p)['usageMetadata' if p=='gemini' else 'usage']
            for encoding,encode in encoders.items():
                with self.subTest(provider=p,encoding=encoding):
                    seen=[]
                    def handler(r,response=response,encoding=encoding,encode=encode):
                        seen.append(1)
                        return httpx2.Response(200,headers={'content-encoding':encoding,'content-type':'application/json'},content=encode(json.dumps(response).encode()))
                    t=StandardReviewTransport(p,MODELS[p],1000,httpx2.MockTransport(handler))
                    result=await service(settings(max_output_tokens=1000),t).analyze(pull_request())
                    self.assertEqual(result.model,MODELS[p]);self.assertEqual(result.usage.total_tokens,150)
                    self.assertEqual(len(seen),1)

    async def test_rewrapped_response_drops_transfer_headers_and_keeps_errors_distinct(self):
        import gzip
        from openai_review_service import OpenAIReviewService
        from test_openai_reviews import pull_request,settings as os_
        body=json.dumps(response_for('openai')).encode()
        t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(lambda r:httpx2.Response(200,headers={'content-encoding':'gzip','content-type':'application/json','x-request-id':'req_synthetic'},content=gzip.compress(body))))
        r=await t.handle_async_request(request_for('openai'));await r.aread()
        self.assertNotIn('content-encoding',r.headers);self.assertEqual(r.headers['content-length'],str(len(body)))
        self.assertEqual(r.headers['x-request-id'],'req_synthetic');self.assertEqual(json.loads(r.content),response_for('openai'))
        # A compressed provider error must surface as a provider error, never as "unreachable".
        error=gzip.compress(json.dumps({'error':{'message':'synthetic','type':'invalid_request_error'}}).encode())
        t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(lambda r:httpx2.Response(400,headers={'content-encoding':'gzip','content-type':'application/json'},content=error)))
        with self.assertRaises(AnalysisError) as failure:await OpenAIReviewService(os_(max_output_tokens=1000),t).analyze(pull_request())
        self.assertEqual(failure.exception.status_code,502);self.assertIn('could not process',failure.exception.message)
        self.assertNotIn('unreachable',failure.exception.message)

    async def test_standard_tiers_are_pinned_once_and_no_second_dispatch(self):
        for p in MODELS:
            seen=[]
            def handler(r):seen.append(json.loads(r.content));return httpx2.Response(200,json=response_for(p))
            t=StandardReviewTransport(p,MODELS[p],1000,httpx2.MockTransport(handler))
            await t.handle_async_request(request_for(p))
            if p!='gemini':self.assertEqual(seen[0]['service_tier'],'default' if p=='openai' else 'standard_only')
            with self.assertRaises(AnalysisError):await t.handle_async_request(request_for(p))
            self.assertEqual(len(seen),1);await t.aclose()
    async def test_unverified_model_tier_missing_usage_and_cache_inconsistencies_rejected(self):
        for p in MODELS:
            original=response_for(p);bad=[]
            d=deepcopy(original);d['modelVersion' if p=='gemini' else 'model']='wrong';bad.append(d)
            d=deepcopy(original);d.pop('modelVersion' if p=='gemini' else 'model');bad.append(d)
            d=deepcopy(original);d.pop('usageMetadata' if p=='gemini' else 'usage');bad.append(d)
            d=deepcopy(original)
            if p=='gemini':d['serviceTier']='priority'
            elif p=='claude':d['usage']['service_tier']='priority'
            else:d['service_tier']='priority'
            bad.append(d)
            d=deepcopy(original)
            if p=='gemini':d['usageMetadata']['cachedContentTokenCount']=1000
            elif p=='claude':d['usage']['cache_creation']['ephemeral_1h_input_tokens']=1000
            else:d['usage']['input_tokens_details']['cached_tokens']=1000
            bad.append(d)
            d=deepcopy(original);d['usageMetadata' if p=='gemini' else 'usage']['candidatesTokenCount' if p=='gemini' else 'output_tokens']=5000;bad.append(d)
            for d in bad:
                calls=[]
                def handler(r):calls.append(1);return httpx2.Response(200,json=d)
                t=StandardReviewTransport(p,MODELS[p],1000,httpx2.MockTransport(handler))
                with self.subTest(provider=p),self.assertRaises(AnalysisError):await t.handle_async_request(request_for(p))
                with self.assertRaises(AnalysisError):await t.handle_async_request(request_for(p))
                self.assertEqual(calls,[1]);await t.aclose()
    async def test_large_outgoing_input_is_rejected_before_dispatch(self):
        calls=[]
        def handler(r):calls.append(1);return httpx2.Response(200,json=response_for('openai'))
        t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(handler))
        r=request_for('openai');body=json.loads(r.content);body['input']='x'*130000
        with self.assertRaises(AnalysisError):await t.handle_async_request(httpx2.Request('POST',r.url,json=body))
        self.assertEqual(calls,[]);await t.aclose()
    async def test_invalid_request_never_reaches_delegate(self):
        for p in MODELS:
            for field,value in [('tools',[{'type':'search'}]),('stream',True),('cachedContent','unpriced-cache')]:
                r=request_for(p);body=json.loads(r.content);body[field]=value
                calls=[]
                def handler(r):calls.append(1);return httpx2.Response(200,json=response_for(p))
                t=StandardReviewTransport(p,MODELS[p],1000,httpx2.MockTransport(handler))
                with self.assertRaises(AnalysisError):await t.handle_async_request(httpx2.Request('POST',r.url,json=body))
                self.assertEqual(calls,[]);await t.aclose()
    async def test_timeouts_and_http_failures_never_retry_or_leak_messages(self):
        for failure in ['timeout','http']:
            calls=[]
            def handler(r):
                calls.append(1)
                if failure=='timeout':raise httpx2.ReadTimeout('synthetic private body')
                return httpx2.Response(429,json={'error':'synthetic private body'})
            t=StandardReviewTransport('openai',MODELS['openai'],1000,httpx2.MockTransport(handler))
            if failure=='timeout':
                with self.assertRaises(httpx2.ReadTimeout):await t.handle_async_request(request_for('openai'))
            else:self.assertEqual((await t.handle_async_request(request_for('openai'))).status_code,429)
            with self.assertRaises(AnalysisError) as e:await t.handle_async_request(request_for('openai'))
            self.assertNotIn('private',str(e.exception));self.assertEqual(calls,[1]);await t.aclose()
    async def test_documented_claude_snapshot_alias_and_combined_reasoning_valid(self):
        d=response_for('claude');d['model']='claude-haiku-4-5-20251001'
        r=request_for('claude');b=json.loads(r.content);b['model']='claude-haiku-4-5'
        t=StandardReviewTransport('claude','claude-haiku-4-5',1000,httpx2.MockTransport(lambda r:httpx2.Response(200,json=d)))
        self.assertEqual((await t.handle_async_request(httpx2.Request('POST',r.url,json=b))).status_code,200);await t.aclose()

class PricingRoutes(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_catalog_is_safe_read_only_and_not_cached(self):
        sign_in(self)
        with patch('main.GitHubService') as github,patch('main.StandardReviewTransport') as provider:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as c:
                for p,n in [('openai',5),('claude',11),('gemini',9)]:
                    r=await c.get('/api/pricing',params={'provider':p});self.assertEqual(r.status_code,200)
                    self.assertEqual(len(r.json()['models']),n);self.assertEqual(r.headers['cache-control'],'no-store')
                    self.assertTrue(all(m['status']=='verified' for m in r.json()['models']))
                self.assertEqual((await c.get('/api/pricing?provider=unknown')).status_code,422)
            github.assert_not_called();provider.assert_not_called()
    async def test_unknown_price_blocks_admin_before_github_or_generation(self):
        from openai_review_service import ReviewSettings
        from model_catalog import get_model_catalog
        sign_in(self);catalog=Mock();catalog.resolve=AsyncMock(return_value='gpt-6-luna')
        main.app.dependency_overrides[get_model_catalog]=lambda:catalog
        self.addCleanup(main.app.dependency_overrides.pop,get_model_catalog,None)
        with patch('main.resolve_price',side_effect=PricingError()),patch('main.ReviewSettings.from_environment',return_value=ReviewSettings(enabled=True,api_key='synthetic')),patch('main.GitHubService') as github,patch('main.OpenAIReviewService') as sdk:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as c:
                r=await c.post('/api/reviews/analyze',json={'url':'https://github.com/example/project/pull/1','provider':'openai','model':'gpt-6-luna'})
            self.assertEqual(r.status_code,503);github.assert_not_called();sdk.assert_not_called()
    async def test_disabled_provider_denies_before_pricing_or_dispatch(self):
        from openai_review_service import ReviewSettings
        sign_in(self)
        with patch('main.resolve_price') as pricing,patch('main.ReviewSettings.from_environment',return_value=ReviewSettings(enabled=False)),patch('main.GitHubService') as github:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as c:
                r=await c.post('/api/reviews/analyze',json={'url':'https://github.com/example/project/pull/1','provider':'openai'})
            self.assertEqual(r.status_code,503);pricing.assert_not_called();github.assert_not_called()
