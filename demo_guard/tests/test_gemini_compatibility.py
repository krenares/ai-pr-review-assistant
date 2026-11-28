"""Synthetic Gemini SDK -> normalizer -> strict guard contracts; no live calls."""
import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import httpx2
from schemas import PullRequestResponse, ChangedFile
from review_common import AnalysisError, prepare_input
from gemini_review_service import GeminiSettings, GeminiReviewService
from demo_guard.core import SafetyError, digest
from demo_guard.runtime import audited_transport
from demo_guard.runner import result_valid

MODELS=('gemini-3.6-flash','gemini-3.5-flash-lite')
PATCH='@@ -1,2 +1,2 @@\n-const limit = 1;\n+const limit = 2;\n export { limit };'

class GeminiCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.flags={k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')}
    def tearDown(self):
        self.assertEqual(self.flags,{k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')})

    async def normalized(self, model, *, findings=None, usage=None, finish='STOP', partial=False, invalid_json=False):
        settings=GeminiSettings(enabled=True,api_key='synthetic-nonfunctional-test-value',model=model,max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0)
        pr=PullRequestResponse(repository='krenares/ai-pr-review-test-cases',number=17,title='Synthetic',description=None,author='synthetic',state='open',source_branch='synthetic-head',target_branch='synthetic-base',changed_files=1,additions=1,deletions=1,files=[ChangedFile(filename='demos/example.ts',status='modified',additions=1,deletions=1,patch=PATCH,patch_status='available')],files_omitted=0,incomplete=partial,warnings=[])
        selected,_=prepare_input(pr,settings)
        payload=json.dumps({'repository':pr.repository,'number':pr.number,'files':selected},ensure_ascii=False)
        slot=dict(provider='gemini',model=model,pr_number=17,payload_sha256=digest(payload.encode()),returned_model_allowlist=[model],diff_characters=len(PATCH),per_request_reservation_ceiling_usd='0.019' if model==MODELS[0] else '0.011')
        text='not-json' if invalid_json else json.dumps({'summary':'Synthetic review.', 'findings':findings or []})
        body=dict(modelVersion=model,candidates=[{'content':{'role':'model','parts':[{'text':text}]},'finishReason':finish,'index':0}],usageMetadata=usage if usage is not None else {'promptTokenCount':20,'candidatesTokenCount':10,'totalTokenCount':30})
        calls=[];events=[]
        def respond(request):calls.append(request);return httpx2.Response(200,json=body)
        transport=audited_transport(slot,payload,lambda kind,data:events.append((kind,data)),httpx2.MockTransport(respond))
        # A mistaken fallback to a real transport must fail, never reach the network.
        with patch('httpx2.AsyncHTTPTransport.handle_async_request',side_effect=AssertionError('Live network prohibited')):
            result=await GeminiReviewService(settings,transport=transport).analyze(pr)
        self.assertEqual(len(calls),1);self.assertEqual([k for k,_ in events],['outgoing','observed'])
        i,o=('0.75','3.75') if model==MODELS[0] else ('0.30','2.50')
        plan=SimpleNamespace(data={'pricing':{'models':{model:dict(input_rate=i,output_rate=o,reservation_input_cost_multiplier='1')}}})
        return result,plan,slot,events[-1][1]

    @staticmethod
    def finding(**changes):
        value=dict(file_path='demos/example.ts',severity='Medium',category='Bug',title='Synthetic issue',explanation='Synthetic explanation.',recommended_fix='Synthetic correction.',diff_line=3)
        value.update(changes)
        return value

    async def test_complete_zero_findings_both_models(self):
        for model in MODELS:
            with self.subTest(model=model):
                r,p,s,o=await self.normalized(model)
                self.assertFalse(r.findings);self.assertFalse(r.coverage.partial)
                self.assertEqual(r.usage.output_tokens,10)
                result_valid(p,s,r.model_dump(mode='json'),o)

    async def test_correct_patch_position_and_null_location_both_models(self):
        for model in MODELS:
            for line in [3,None]:
                with self.subTest(model=model,line=line):
                    r,p,s,o=await self.normalized(model,findings=[self.finding(diff_line=line)])
                    self.assertEqual(r.findings[0].diff_line,line);self.assertFalse(r.coverage.warnings)
                    result_valid(p,s,r.model_dump(mode='json'),o)

    async def test_invalid_patch_positions_normalize_to_warning_and_are_rejected(self):
        for model in MODELS:
            for line in [1,999]:
                with self.subTest(model=model,line=line):
                    r,p,s,o=await self.normalized(model,findings=[self.finding(diff_line=line)])
                    self.assertTrue(r.coverage.partial);self.assertIsNone(r.findings[0].diff_line)
                    self.assertIn('An unreliable diff line reference was removed.',r.coverage.warnings)
                    with self.assertRaises(SafetyError) as error:result_valid(p,s,r.model_dump(mode='json'),o)
                    self.assertEqual(error.exception.code,'FINDING_LOCATION')

    async def test_findings_outside_input_are_discarded_and_guard_rejects_coverage(self):
        for model in MODELS:
            with self.subTest(model=model):
                r,p,s,o=await self.normalized(model,findings=[self.finding(file_path='not-analyzed.ts')])
                self.assertFalse(r.findings);self.assertTrue(r.coverage.partial)
                with self.assertRaises(SafetyError) as error:result_valid(p,s,r.model_dump(mode='json'),o)
                self.assertEqual(error.exception.code,'COVERAGE_WARNINGS')

    async def test_unknown_thinking_zero_positive_and_cached_usage_match_guard(self):
        usages=[{'promptTokenCount':20,'candidatesTokenCount':10,'totalTokenCount':30},
                {'promptTokenCount':20,'candidatesTokenCount':10,'thoughtsTokenCount':0,'totalTokenCount':30},
                {'promptTokenCount':20,'candidatesTokenCount':10,'thoughtsTokenCount':15,'cachedContentTokenCount':5,'totalTokenCount':45}]
        for model in MODELS:
            for usage in usages:
                with self.subTest(model=model,usage=usage):
                    r,p,s,o=await self.normalized(model,usage=usage)
                    self.assertEqual(r.usage.input_tokens,o['usage']['input_tokens'])
                    self.assertEqual(r.usage.output_tokens,o['usage']['output_tokens'])
                    self.assertEqual(r.usage.total_tokens,o['usage']['total_tokens'])
                    result_valid(p,s,r.model_dump(mode='json'),o)

    async def test_missing_malformed_and_inconsistent_usage_fail_without_fallback(self):
        for model in MODELS:
            for usage in [{},{'promptTokenCount':True,'candidatesTokenCount':10,'totalTokenCount':11},
                          {'promptTokenCount':20,'candidatesTokenCount':10,'totalTokenCount':99}]:
                with self.subTest(model=model,usage=usage),self.assertRaises(SafetyError):
                    await self.normalized(model,usage=usage)

    async def test_truncated_json_and_incomplete_generation_fail(self):
        for model in MODELS:
            for change in [{'invalid_json':True},{'finish':'MAX_TOKENS'}]:
                with self.subTest(model=model,change=change),self.assertRaises(AnalysisError):
                    await self.normalized(model,**change)

    async def test_partial_input_and_duplicate_findings_keep_existing_semantics(self):
        for model in MODELS:
            with self.subTest(model=model):
                finding=self.finding()
                r,p,s,o=await self.normalized(model,findings=[finding,copy.deepcopy(finding)])
                self.assertEqual(len(r.findings),2);result_valid(p,s,r.model_dump(mode='json'),o)
                r,p,s,o=await self.normalized(model,partial=True)
                self.assertTrue(r.coverage.partial)
                with self.assertRaises(SafetyError) as error:result_valid(p,s,r.model_dump(mode='json'),o)
                self.assertEqual(error.exception.code,'COVERAGE_INCOMPLETE')
