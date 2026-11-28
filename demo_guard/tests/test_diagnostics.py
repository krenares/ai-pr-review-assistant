"""Offline diagnostic contracts; all ledgers and approvals are synthetic and temporary."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import httpx2

from demo_guard import core
from demo_guard.diagnostics import CODES, STAGES, diagnostic
from demo_guard.runner import execute, result_valid, cost, evidence
from demo_guard.runtime import audited_transport
from demo_guard.tests.support import plan_file, approval, FakeRuntime, analysis, observation, write

MARKER = 'synthetic-private-diagnostic-do-not-log'

class DiagnosticTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncio
        asyncio.get_running_loop().set_debug(False)

    def fixture(self, directory):
        p=core.Plan(plan_file(directory));a=approval(directory/'approval.json',p)
        return p,a,FakeRuntime(p)

    async def test_rejected_result_codes_no_persistence_no_next_dispatch_or_replay(self):
        finding=dict(file_path='other.py',severity='Medium',category='Bug',title='Synthetic',explanation=MARKER,recommended_fix='Synthetic',diff_line=None)
        # Every vector must stop on the first slot, retaining its full hold.
        vectors=[
            ('RESULT_SCHEMA', lambda a,o:a.update(extra=MARKER)),
            ('RESULT_SCHEMA', lambda a,o:a.update(findings='not-a-list')),
            ('RESULT_SENSITIVE', lambda a,o:a.update(summary="password = '"+MARKER+"'")),
            ('RESULT_SENSITIVE', lambda a,o:a.update(summary='password = "'+MARKER+'"')),
            ('RESULT_SENSITIVE', lambda a,o:a.update(findings=[{**finding,'file_path':'demos/toy.py','recommended_fix':'api_key = "'+MARKER+'"'}])),
            ('MODEL_IDENTITY', lambda a,o:o.update(model='unexpected-model')),
            ('MODEL_IDENTITY', lambda a,o:a.update(model='unexpected-model')),
            ('RESULT_IDENTITY', lambda a,o:a.update(number=99)),
            ('PROVIDER_HTTP', lambda a,o:o.update(http_status=503)),
            ('COVERAGE_INCOMPLETE', lambda a,o:a['coverage'].update(partial=True)),
            ('COVERAGE_INCOMPLETE', lambda a,o:a['coverage'].update(files_not_retrieved=1)),
            ('COVERAGE_WARNINGS', lambda a,o:a['coverage'].update(warnings=[MARKER])),
            ('FINDING_LOCATION', lambda a,o:a['coverage'].update(warnings=['An unreliable diff line reference was removed.'])),
            ('FINDING_LOCATION', lambda a,o:a.update(findings=[finding])),
            ('DIFF_COVERAGE', lambda a,o:a['coverage'].update(diff_characters=51)),
            ('USAGE_UNAVAILABLE', lambda a,o:o.update(usage=None)),
            ('USAGE_INCONSISTENT', lambda a,o:a['usage'].update(output_tokens=9)),
            ('USAGE_INCONSISTENT', lambda a,o:o['usage'].update(total_tokens=999)),
            ('USAGE_LIMIT', lambda a,o:o['usage'].update(input_tokens=10001,total_tokens=10011)),
        ]
        for code,mutate in vectors:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                p,a,r=self.fixture(Path(tmp))
                async def generate(slot,capture):
                    r.generated.append(slot['request_id']);value=analysis(slot);obs=observation(slot);mutate(value,obs)
                    capture('outgoing',dict(body_sha256='1'*64,payload_sha256=slot['payload_sha256'],wire_bytes=1000))
                    capture('observed',obs);return value
                r.generate=generate
                with self.assertRaises(core.SafetyError) as caught:
                    await execute(p,a,lambda _:r,sleep=AsyncMock())
                self.assertEqual(caught.exception.code,code)
                j=core.Journal(p);state=j.load();halt=j.events[-1]['data']
                self.assertEqual(halt,dict(category='SafetyError',code=code,stage='result_validation'))
                self.assertNotIn(MARKER,json.dumps(j.events))
                self.assertFalse(r.saved);self.assertEqual(len(r.generated),1)
                self.assertEqual(state['held_usd'],'0.010');self.assertTrue(state['halted'])
                with self.assertRaises(core.SafetyError) as replay:
                    await execute(p,a,lambda _:r,sleep=AsyncMock())
                self.assertEqual(replay.exception.code,'CAMPAIGN_ALREADY_CONSUMED')
                self.assertEqual(len(r.generated),1)

    async def test_stage_failures_preserve_consumption_and_redact_arbitrary_messages(self):
        vectors=[('persist','persistence','PERSISTENCE_FAILED'),
                 ('verify_saved','persistence_verification','PERSISTENCE_VERIFICATION'),
                 ('check_ready','readiness','READINESS_FAILED'),
                 ('ensure_disabled','disabled_check','PROVIDERS_NOT_DISABLED'),
                 ('recheck','revision_check','REVISION_CHECK_FAILED')]
        for method,stage,code in vectors:
            with self.subTest(method=method),tempfile.TemporaryDirectory() as tmp:
                p,a,r=self.fixture(Path(tmp));getattr(r,method)
                # Initial disabled failure precedes journal creation, matching original behavior.
                if method=='ensure_disabled':
                    original=r.ensure_disabled;calls=0
                    async def disabled():
                        nonlocal calls
                        calls+=1
                        if calls==2:raise RuntimeError(MARKER)
                    r.ensure_disabled=disabled
                else:setattr(r,method,AsyncMock(side_effect=RuntimeError(MARKER)))
                with self.assertRaises(core.SafetyError) as error:await execute(p,a,lambda _:r,sleep=AsyncMock())
                self.assertEqual((error.exception.code,error.exception.failure_stage),(code,stage))
                j=core.Journal(p);state=j.load()
                self.assertEqual(j.events[-1]['data']['stage'],stage)
                self.assertNotIn(MARKER,json.dumps(j.events))
                self.assertEqual(len(r.saved),1 if method=='verify_saved' else 0)
                self.assertLessEqual(len(r.generated),1)
                if method in ['persist','verify_saved']:self.assertEqual(state['held_usd'],'0.010')

    async def test_invalid_persisted_id_has_distinct_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,a,r=self.fixture(Path(tmp));r.persist=AsyncMock(return_value='invalid-id')
            with self.assertRaises(core.SafetyError) as error:await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(error.exception.code,'PERSISTENCE_ID');self.assertEqual(len(r.generated),1)

    def test_cost_and_input_validation_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,_,_=self.fixture(Path(tmp));slot=p.slots[0]
            vectors=[(None,'USAGE_UNAVAILABLE'),(dict(input_tokens=True,output_tokens=1,total_tokens=2),'USAGE_INVALID'),
                     (dict(input_tokens=1,output_tokens=1,total_tokens=3),'USAGE_INCONSISTENT'),
                     (dict(input_tokens=10001,output_tokens=1,total_tokens=10002),'USAGE_LIMIT')]
            for usage,code in vectors:
                with self.subTest(code=code),self.assertRaises(core.SafetyError) as error:cost(p,slot,usage)
                self.assertEqual(error.exception.code,code)
            expensive=copy.deepcopy(p.data);expensive['pricing']['models'][slot['model']]['input_rate']='100'
            with self.assertRaises(core.SafetyError) as error:cost(SimpleNamespace(data=expensive),slot,dict(input_tokens=1000,output_tokens=1,total_tokens=1001))
            self.assertEqual(error.exception.code,'COST_LIMIT')
            ev={**p.cases[slot['pr_number']], 'diff_characters':slot['diff_characters'],'files':1,'partial':False,'input_byte_basis':100}
            for change,code in [({'head_sha':'0'*40},'INPUT_BINDING'),({'partial':True},'INPUT_COVERAGE'),({'input_byte_basis':10001},'INPUT_LIMIT')]:
                with self.subTest(code=code),self.assertRaises(core.SafetyError) as error:evidence(p,slot,{**ev,**change})
                self.assertEqual(error.exception.code,code)

    def test_authorization_codes_without_execution(self):
        vectors=[({'approved':False},'AUTHORIZATION_FAILED'),({'guard_sha256':'0'*64},'AUTHORIZATION_BINDING'),
                 ({'maximum_usd':'0.31'},'AUTHORIZATION_LIMITS'),({'sdk_versions':{}},'AUTHORIZATION_SDK'),
                 ({'pricing_sha256':'0'*64},'AUTHORIZATION_PRICING'),
                 ({'expires_at':(core.now()-timedelta(seconds=1)).isoformat()},'AUTHORIZATION_EXPIRED')]
        for change,code in vectors:
            with self.subTest(code=code),tempfile.TemporaryDirectory() as tmp:
                p,a,_=self.fixture(Path(tmp));data=json.loads(a.path.read_text());data.update(change);write(a.path,data)
                with self.assertRaises(core.SafetyError) as error:core.Approval(a.path,p)
                self.assertEqual(error.exception.code,code)
                self.assertFalse((p.directory/'execution-claim.json').exists())
                with self.assertRaises(core.SafetyError) as changed:a.validate()
                self.assertEqual(changed.exception.code,'AUTHORIZATION_CHANGED')

    async def test_expired_inflight_authorization_preserves_observation_and_precise_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,a,r=self.fixture(Path(tmp));original=r.generate
            async def generate(slot,capture):
                def wrapper(kind,data):
                    if kind=='observed':
                        approval_data=json.loads(a.path.read_text());approval_data['expires_at']=(core.now()-timedelta(seconds=1)).isoformat()
                        write(a.path,approval_data)
                    capture(kind,data)
                return await original(slot,wrapper)
            r.generate=generate
            with self.assertRaises(core.SafetyError) as error:await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(error.exception.code,'AUTHORIZATION_CHANGED')
            self.assertEqual(error.exception.failure_stage,'authorization')
            j=core.Journal(p);j.load();self.assertEqual(j.events[-2]['kind'],'observed');self.assertFalse(r.saved)

    async def test_transport_failure_codes_stages_and_zero_extra_dispatch(self):
        from review_common import INSTRUCTIONS
        from review_schemas import ModelReview
        payload='{}';model='gpt-6-luna';slot=dict(provider='openai',model=model,payload_sha256=core.digest(payload.encode()),returned_model_allowlist=[model])
        body=dict(model=model,max_output_tokens=3000,store=False,reasoning={'effort':'low'},input=[{'role':'user','content':payload}],instructions=INSTRUCTIONS,text={'format':{'schema':ModelReview.model_json_schema()}})
        vectors=[('destination','TRANSPORT_DESTINATION','outgoing_validation'),('payload','TRANSPORT_PAYLOAD','outgoing_validation'),
                 ('model','MODEL_IDENTITY','outgoing_validation'),('profile','TRANSPORT_PROFILE','outgoing_validation'),
                 ('http','PROVIDER_HTTP','provider_observation'),('returned','MODEL_IDENTITY','provider_observation'),
                 ('usage','USAGE_UNAVAILABLE','provider_observation'),('invalid_usage','USAGE_INVALID','provider_observation'),
                 ('inconsistent_usage','USAGE_INCONSISTENT','provider_observation'),('schema','RESULT_SCHEMA','provider_observation')]
        for change,code,stage in vectors:
            with self.subTest(change=change):
                data=copy.deepcopy(body);url='https://api.openai.com/v1/responses';status=200
                response=dict(model=model,usage=dict(input_tokens=20,output_tokens=10,total_tokens=30))
                if change=='destination':url='https://example.invalid/v1/responses'
                elif change=='payload':data['input'][0]['content']=MARKER
                elif change=='model':data['model']='unexpected'
                elif change=='profile':data['max_output_tokens']=9999
                elif change=='http':status=503
                elif change=='returned':response['model']='unexpected'
                elif change=='usage':response.pop('usage')
                elif change=='invalid_usage':response['usage']['input_tokens']=True
                elif change=='inconsistent_usage':response['usage']['total_tokens']=999
                elif change=='schema':response=None
                delegate=AsyncMock();delegate.handle_async_request.return_value=httpx2.Response(status,json=response)
                if change=='schema':delegate.handle_async_request.return_value=httpx2.Response(status,content=b'not-json')
                events=[];transport=audited_transport(slot,payload,lambda k,d:events.append((k,d)),delegate)
                with self.assertRaises(core.SafetyError) as error:await transport.handle_async_request(httpx2.Request('POST',url,json=data))
                self.assertEqual(diagnostic(error.exception,'provider_generation'),dict(category='SafetyError',code=code,stage=stage))
                self.assertNotIn(MARKER,json.dumps(events))
                self.assertLessEqual(delegate.handle_async_request.await_count,1)
                if stage=='outgoing_validation':delegate.handle_async_request.assert_not_awaited()

    def test_diagnostics_allowlist_rejects_hostile_exception_metadata(self):
        error=core.SafetyError(MARKER,code=MARKER);error.code=MARKER;error.failure_stage=MARKER
        self.assertEqual(diagnostic(error,MARKER),dict(category='SafetyError',code='SAFETY_CHECK_FAILED',stage='unknown'))
        hostile=type(MARKER,(RuntimeError,),{})(MARKER)
        self.assertEqual(diagnostic(hostile,'persistence'),dict(category='UnexpectedError',code='PERSISTENCE_FAILED',stage='persistence'))
        for e in [error,hostile,TimeoutError(MARKER),KeyboardInterrupt(MARKER)]:
            value=diagnostic(e,'provider_generation')
            self.assertIn(value['code'],CODES);self.assertIn(value['stage'],STAGES)
            self.assertNotIn(MARKER,json.dumps(value));self.assertLess(len(json.dumps(value)),180)

    def test_cli_redacts_messages_and_exposes_only_allowlisted_code_and_stage(self):
        from demo_guard.__main__ import main
        error=core.SafetyError(MARKER,code='COVERAGE_WARNINGS');error.failure_stage='result_validation'
        with patch('sys.argv',['demo_guard','--plan','synthetic']),patch('demo_guard.__main__.Plan',side_effect=error),redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(),1)
        value=json.loads(output.getvalue());self.assertEqual(value['code'],'COVERAGE_WARNINGS')
        self.assertEqual(value['stage'],'result_validation');self.assertNotIn(MARKER,output.getvalue())

    async def test_legacy_halt_records_still_load_without_rewriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,a,_=self.fixture(Path(tmp));j=core.Journal(p)
            with j.locked():j.begin(a);j.append('halt',None,{'category':'SafetyError'})
            before={f.name:f.read_bytes() for f in j.home.glob('*.json')}
            self.assertTrue(core.Journal(p).load()['halted'])
            self.assertEqual(before,{f.name:f.read_bytes() for f in j.home.glob('*.json')})
