import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
import httpx2
from demo_guard.core import SafetyError,digest
from demo_guard.runtime import audited_transport,native_usage,Runtime
from review_common import INSTRUCTIONS,prepare_input
from review_schemas import ModelReview
from test_review_persistence import pull_request

class WireTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_sdk_services_match_audited_wire_contract_all_five_models(self):
        from openai_review_service import ReviewSettings,OpenAIReviewService
        from claude_review_service import ClaudeSettings,ClaudeReviewService
        from gemini_review_service import GeminiSettings,GeminiReviewService
        original_flags={k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')}
        for provider,model,settings_cls,service_cls in [
            ('openai','gpt-6-luna',ReviewSettings,OpenAIReviewService),('openai','gpt-6.2-sol',ReviewSettings,OpenAIReviewService),
            ('claude','claude-haiku-5-5',ClaudeSettings,ClaudeReviewService),
            ('gemini','gemini-3.6-flash',GeminiSettings,GeminiReviewService),('gemini','gemini-3.5-flash-lite',GeminiSettings,GeminiReviewService),
        ]:
            with self.subTest(provider=provider,model=model):
                # In-memory settings only; no environment flag or credential file is changed.
                settings=settings_cls(enabled=True,api_key='synthetic-demo-test-value',model=model,max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0)
                pr=pull_request().model_copy(deep=True);pr.files=pr.files[:1];pr.changed_files=1
                selected,_=prepare_input(pr,settings)
                payload=json.dumps({'repository':pr.repository,'number':pr.number,'files':selected},ensure_ascii=False)
                slot={'provider':provider,'model':model,'payload_sha256':digest(payload.encode()),'returned_model_allowlist':[model]}
                text=json.dumps({'summary':'Synthetic complete review.','findings':[]});calls=[];events=[]
                if provider=='openai':
                    body={'id':'resp_demo','object':'response','created_at':1,'status':'completed','model':model,'output':[{'id':'msg_demo','type':'message','status':'completed','role':'assistant','content':[{'type':'output_text','text':text,'annotations':[]}]}],'usage':{'input_tokens':20,'output_tokens':10,'total_tokens':30}}
                elif provider=='claude':
                    body={'id':'msg_demo','type':'message','role':'assistant','model':model,'content':[{'type':'text','text':text}],'stop_reason':'end_turn','usage':{'input_tokens':20,'output_tokens':10}}
                else:
                    body={'modelVersion':model,'candidates':[{'content':{'role':'model','parts':[{'text':text}]},'finishReason':'STOP','index':0}],'usageMetadata':{'promptTokenCount':20,'candidatesTokenCount':10,'thoughtsTokenCount':0,'totalTokenCount':30}}
                def respond(request):calls.append(request);return httpx2.Response(200,json=body)
                transport=audited_transport(slot,payload,lambda kind,data:events.append((kind,data)),httpx2.MockTransport(respond))
                result=await service_cls(settings,transport=transport).analyze(pr)
                self.assertEqual(result.model,model);self.assertEqual(len(calls),1)
                self.assertEqual([kind for kind,_ in events],['outgoing','observed'])
                self.assertEqual(events[0][1]['payload_sha256'],slot['payload_sha256'])
                self.assertEqual(events[1][1]['usage']['total_tokens'],30)
        self.assertEqual(original_flags,{k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')})

    def test_usage_includes_thinking_and_cache_creation_without_double_counting(self):
        usage=native_usage('gemini',{'usageMetadata':{'promptTokenCount':20,'candidatesTokenCount':10,'thoughtsTokenCount':15,'cachedContentTokenCount':5,'totalTokenCount':45}})
        self.assertEqual((usage['input_tokens'],usage['output_tokens']),(20,25))
        usage=native_usage('claude',{'usage':{'input_tokens':20,'output_tokens':10,'cache_read_input_tokens':5,'cache_creation_input_tokens':15}})
        self.assertEqual((usage['input_tokens'],usage['total_tokens']),(40,50))
        usage=native_usage('openai',{'usage':{'input_tokens':20,'output_tokens':10,'total_tokens':30,'output_tokens_details':{'reasoning_tokens':4}}})
        self.assertEqual(usage['response_tokens'],6)
    def test_missing_invalid_and_inconsistent_usage_fail(self):
        for body in [{},{'usage':{}},{'usage':{'input_tokens':True,'output_tokens':2,'total_tokens':3}},{'usage':{'input_tokens':1,'output_tokens':2,'total_tokens':2}}]:
            with self.assertRaises(SafetyError):native_usage('openai',body)
    async def test_unexpected_destination_or_changed_payload_stops_before_delegate(self):
        model='gpt-6-luna';payload='{}';slot={'provider':'openai','model':model,'payload_sha256':digest(payload.encode()),'returned_model_allowlist':[model]}
        data={'model':model,'max_output_tokens':3000,'store':False,'reasoning':{'effort':'low'},'input':[{'role':'user','content':payload}],'instructions':INSTRUCTIONS,'text':{'format':{'schema':ModelReview.model_json_schema()}}}
        for url,change in [('https://unexpected.invalid/v1/responses',False),('https://api.openai.com/v1/responses',True)]:
            body=json.loads(json.dumps(data))
            if change:body['input'][0]['content']='changed'
            delegate=AsyncMock();transport=audited_transport(slot,payload,lambda *_:None,delegate)
            with self.assertRaises(SafetyError):await transport.handle_async_request(httpx2.Request('POST',url,json=body))
            delegate.handle_async_request.assert_not_awaited()
    async def test_transport_does_not_retry_after_ambiguous_failure(self):
        model='gpt-6-luna';payload='{}';slot={'provider':'openai','model':model,'payload_sha256':digest(payload.encode()),'returned_model_allowlist':[model]}
        data={'model':model,'max_output_tokens':3000,'store':False,'reasoning':{'effort':'low'},'input':[{'role':'user','content':payload}],'instructions':INSTRUCTIONS,'text':{'format':{'schema':ModelReview.model_json_schema()}}}
        delegate=AsyncMock();delegate.handle_async_request.side_effect=TimeoutError()
        transport=audited_transport(slot,payload,lambda *_:None,delegate)
        with self.assertRaises(TimeoutError):await transport.handle_async_request(httpx2.Request('POST','https://api.openai.com/v1/responses',json=data))
        with self.assertRaises(SafetyError):await transport.handle_async_request(httpx2.Request('POST','https://api.openai.com/v1/responses',json=data))
        self.assertEqual(delegate.handle_async_request.await_count,1)
    async def test_cleanup_clears_object_settings_and_keeps_flags_disabled(self):
        runtime=Runtime.__new__(Runtime);runtime.prepared={'x':'synthetic'};runtime.settings={'x':'synthetic'}
        runtime.ensure_disabled=AsyncMock()
        from unittest.mock import patch
        with patch.dict(os.environ,{p+'_ANALYSIS_ENABLED':'false' for p in ['OPENAI','ANTHROPIC','GEMINI']}):
            await runtime.close_disabled()
            self.assertTrue(all(os.environ[p+'_ANALYSIS_ENABLED']=='false' for p in ['OPENAI','ANTHROPIC','GEMINI']))
        self.assertEqual(runtime.settings,{});self.assertEqual(runtime.prepared,{})

    async def test_real_saved_verification_preserves_duplicate_findings_and_null_locations(self):
        from uuid import UUID
        from unittest.mock import patch,Mock
        from review_persistence_service import source_line_number
        from demo_guard.tests.support import analysis
        slot={'request_id':'DEMO-REVIEW-01','pr_number':16,'provider':'openai','model':'gpt-6-luna','diff_characters':50}
        runtime=Runtime.__new__(Runtime);pr=pull_request();pr.files=pr.files[:1]
        runtime.prepared={slot['request_id']:(pr,'{}')}
        a=analysis(slot)
        common=dict(file_path=pr.files[0].filename,severity='Medium',category='Bug',title='Synthetic issue',explanation='Synthetic explanation',recommended_fix='Synthetic correction')
        a['findings']=[dict(**common,diff_line=None),dict(**common,diff_line=4)]
        saved=SimpleNamespace(id=UUID(int=1),repository_owner='krenares',repository_name='ai-pr-review-test-cases',pr_number=16,provider='OpenAI',requested_model_identifier=slot['model'],model_identifier=slot['model'],summary=a['summary'],input_tokens=20,output_tokens=10,files_analyzed=1,diff_characters_analyzed=50,status='completed',is_partial=False,
          reviewed_files=[SimpleNamespace(analyzed=True,file_path=pr.files[0].filename)],
          findings=[SimpleNamespace(**{k:v for k,v in common.items() if k!='recommended_fix'},recommendation=common['recommended_fix'],line_number=source_line_number(pr.files[0].patch,f['diff_line'])) for f in reversed(a['findings'])])
        with patch('review_persistence_service.ReviewPersistenceService',return_value=SimpleNamespace(get=Mock(return_value=saved))):
            self.assertTrue(await runtime.verify_saved(slot,a,str(saved.id)))
            saved.output_tokens=999
            self.assertFalse(await runtime.verify_saved(slot,a,str(saved.id)))

    async def test_immutable_prepare_hashes_source_diff_and_actual_payload_without_network(self):
        import base64,difflib
        from unittest.mock import Mock
        from schemas import PullRequestResponse,ChangedFile
        from demo_guard.core import digest
        before='def value():\n    return 1\n';after='def value():\n    return 2\n';filename='demos/toy.py'
        canonical=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile=filename,tofile=filename))
        patch=''.join(canonical.splitlines(True)[2:]).rstrip('\n')
        case=dict(base_sha='a'*40,head_sha='b'*40,merge_base_sha='a'*40,baseline_sha256=digest(before.encode()),head_sha256=digest(after.encode()),canonical_diff_sha256=digest(canonical.encode()),base_branch='demo/base/toy',head_branch='demo/head/toy')
        slot=dict(request_id='DEMO-REVIEW-01',pr_number=16,base_sha=case['base_sha'],head_sha=case['head_sha'],patch_sha256=digest(patch.encode()))
        runtime=Runtime.__new__(Runtime);runtime.plan=SimpleNamespace(cases={16:case});runtime.settings={slot['request_id']:SimpleNamespace(max_files=1,max_diff_characters=3000)};runtime.prepared={}
        runtime.pointers=Mock(return_value={'title':'Synthetic','user':{'login':'synthetic'}})
        comparison={'merge_base_commit':{'sha':case['base_sha']},'ahead_by':1,'files':[{'filename':filename,'status':'modified','sha':'c'*40,'additions':1,'deletions':1,'patch':patch}]}
        values={'compare/'+case['base_sha']+'...'+case['head_sha']:comparison,
          'contents/'+filename+'?ref='+case['base_sha']:{'sha':'d'*40},
          'git/blobs/'+'c'*40:{'encoding':'base64','content':base64.b64encode(after.encode()).decode()},
          'git/blobs/'+'d'*40:{'encoding':'base64','content':base64.b64encode(before.encode()).decode()}}
        runtime.gh=Mock(side_effect=lambda path:values[path])
        result=await runtime.prepare(slot)
        self.assertEqual(result['head_sha256'],case['head_sha256']);self.assertEqual(result['canonical_diff_sha256'],case['canonical_diff_sha256'])
        self.assertEqual(result['payload_sha256'],digest(runtime.prepared[slot['request_id']][1].encode()))
        self.assertFalse(result['partial']);self.assertEqual(runtime.pointers.call_count,2)
        values['git/blobs/'+'c'*40]['content']=base64.b64encode(b'changed source').decode()
        with self.assertRaises(SafetyError):await runtime.prepare(slot)

    def test_environment_loader_cannot_enable_global_flags(self):
        from unittest.mock import patch
        from demo_guard.core import PRODUCTION_PLAN
        def simulated_loader(*args,**kwargs):
            self.assertIs(kwargs['override'],False)
            for prefix in ['OPENAI','ANTHROPIC','GEMINI']:
                # Models dotenv's override=False semantics; preseeded false must win.
                os.environ.setdefault(prefix+'_ANALYSIS_ENABLED','true')
        with patch.dict(os.environ,{},clear=True),patch('dotenv.load_dotenv',side_effect=simulated_loader):
            runtime=Runtime(SimpleNamespace(path=PRODUCTION_PLAN.resolve()))
            self.assertTrue(all(os.environ[p+'_ANALYSIS_ENABLED']=='false' for p in ['OPENAI','ANTHROPIC','GEMINI']))
            self.assertEqual(runtime.settings,{})

    def test_enabled_inherited_configuration_rejected_before_secret_loading(self):
        from unittest.mock import patch
        from demo_guard.core import PRODUCTION_PLAN
        original=dict(os.environ)
        with patch('demo_guard.runtime.os.getenv',return_value='true'),patch('dotenv.load_dotenv') as loader:
            with self.assertRaises(SafetyError):Runtime(SimpleNamespace(path=PRODUCTION_PLAN.resolve()))
            loader.assert_not_called()
        self.assertTrue(dict(os.environ)==original,'Environment changed')

    async def test_concurrent_yielding_transport_entries_dispatch_at_most_once(self):
        import asyncio
        payload='{}';model='gpt-6-luna'
        slot=dict(provider='openai',model=model,payload_sha256=digest(payload.encode()),returned_model_allowlist=[model])
        body=dict(model=model,max_output_tokens=3000,store=False,reasoning={'effort':'low'},input=[{'role':'user','content':payload}],instructions=INSTRUCTIONS,text={'format':{'schema':ModelReview.model_json_schema()}})
        raw=json.dumps(body).encode();calls=[];events=[]
        class Yielding(httpx2.AsyncByteStream):
            async def __aiter__(self):
                await asyncio.sleep(0)
                yield raw
        def respond(request):
            calls.append(request)
            return httpx2.Response(200,json=dict(model=model,usage=dict(input_tokens=20,output_tokens=10,total_tokens=30)))
        transport=audited_transport(slot,payload,lambda k,d:events.append(k),httpx2.MockTransport(respond))
        requests=[httpx2.Request('POST','https://api.openai.com/v1/responses',stream=Yielding()) for _ in range(2)]
        results=await asyncio.gather(*(transport.handle_async_request(r) for r in requests),return_exceptions=True)
        self.assertEqual(len(calls),1);self.assertEqual(events,['outgoing','observed'])
        errors=[e for e in results if isinstance(e,SafetyError)]
        self.assertEqual(len(errors),1);self.assertEqual(errors[0].code,'DUPLICATE_DISPATCH')

    async def test_failed_validation_does_not_release_transport_entry(self):
        slot=dict(provider='openai',model='gpt-6-luna',payload_sha256=digest(b'{}'),returned_model_allowlist=['gpt-6-luna'])
        delegate=AsyncMock();transport=audited_transport(slot,'{}',lambda *_:None,delegate)
        with self.assertRaises(Exception):await transport.handle_async_request(httpx2.Request('POST','https://example.invalid',content=b'not-json'))
        with self.assertRaises(SafetyError) as error:await transport.handle_async_request(httpx2.Request('POST','https://example.invalid',json={}))
        self.assertEqual(error.exception.code,'DUPLICATE_DISPATCH');delegate.handle_async_request.assert_not_awaited()

    async def test_installed_claude_debug_logs_are_suppressed_and_threshold_restored(self):
        import io,logging
        from demo_guard.diagnostics import quiet_execution
        from claude_review_service import ClaudeReviewService,ClaudeSettings
        marker='SYNTHETIC_SOURCE_LOG_MARKER'
        fake_key='synthetic-nonfunctional-log-test-value'
        pr=pull_request().model_copy(deep=True);pr.files=pr.files[:1];pr.changed_files=1
        pr.files[0].patch+='\n+ # '+marker
        model='claude-haiku-5-5'
        body=dict(id='msg_synthetic',type='message',role='assistant',model=model,content=[{'type':'text','text':json.dumps({'summary':'Synthetic review.','findings':[]})}],stop_reason='end_turn',usage=dict(input_tokens=20,output_tokens=10))
        settings=ClaudeSettings(enabled=True,api_key=fake_key,model=model,max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0)
        stream=io.StringIO();logger=logging.getLogger('anthropic._base_client');handler=logging.StreamHandler(stream)
        old=(logger.handlers[:],logger.level,logger.disabled,logger.propagate,logging.root.manager.disable)
        try:
            logger.handlers=[handler];logger.setLevel(logging.DEBUG);logger.disabled=False;logger.propagate=False
            logging.disable(logging.NOTSET)
            async def call():
                return await ClaudeReviewService(settings,transport=httpx2.MockTransport(lambda _:httpx2.Response(200,json=body))).analyze(pr)
            # Reproduce only with synthetic data and a mock transport, never a real key.
            await call();self.assertTrue(marker in stream.getvalue(),'Expected synthetic SDK DEBUG reproduction')
            stream.seek(0);stream.truncate(0)
            await quiet_execution(call)()
            self.assertNotIn(marker,stream.getvalue());self.assertNotIn(fake_key,stream.getvalue())
            self.assertNotIn('Request options:',stream.getvalue());self.assertEqual(logging.root.manager.disable,logging.NOTSET)
            logger.debug('safe-after-guard');self.assertIn('safe-after-guard',stream.getvalue())
        finally:
            logger.handlers,logger.level,logger.disabled,logger.propagate=old[:4];logging.disable(old[4])

    async def test_log_suppression_restores_threshold_on_exception_and_cancel(self):
        import asyncio,logging
        from demo_guard.diagnostics import quiet_execution
        original=logging.root.manager.disable
        for exception in [RuntimeError('synthetic'),asyncio.CancelledError()]:
            @quiet_execution
            async def call():
                self.assertGreaterEqual(logging.root.manager.disable,logging.CRITICAL)
                raise exception
            with self.assertRaises(type(exception)):await call()
            self.assertEqual(logging.root.manager.disable,original)

    def test_github_subprocess_has_minimal_environment_and_explicit_host(self):
        from unittest.mock import patch
        runtime=Runtime.__new__(Runtime)
        env={'PATH':'/synthetic/bin','HOME':'/synthetic/home','GH_TOKEN':'synthetic-github-only',
             'GH_HOST':'unexpected.invalid','GH_DEBUG':'api','OPENAI_API_KEY':'synthetic-openai',
             'ANTHROPIC_API_KEY':'synthetic-claude','GEMINI_API_KEY':'synthetic-gemini','DATABASE_URL':'synthetic-db'}
        with patch.dict(os.environ,env,clear=True),patch('demo_guard.runtime.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'{}')) as run:
            self.assertEqual(runtime.gh('pulls/17'),{})
            args,kwargs=run.call_args
            self.assertEqual(args[0],['gh','api','--hostname','github.com','repos/krenares/ai-pr-review-test-cases/pulls/17'])
            self.assertTrue({'PATH','HOME','GH_TOKEN'}<=set(kwargs['env']))
            self.assertTrue({'OPENAI_API_KEY','ANTHROPIC_API_KEY','GEMINI_API_KEY','DATABASE_URL','GH_DEBUG','GH_HOST'}.isdisjoint(kwargs['env']))
            self.assertEqual(kwargs['env']['GH_PROMPT_DISABLED'],'1')

    def test_isolation_probe_requires_refused_ipv4_and_ipv6_api_and_vite_ports(self):
        import errno
        from unittest.mock import patch,MagicMock
        from demo_guard.runtime import assert_application_stopped
        probe=MagicMock();probe.__enter__.return_value=probe;probe.connect_ex.return_value=errno.ECONNREFUSED
        with patch('socket.socket',return_value=probe):assert_application_stopped()
        self.assertEqual([c.args[0] for c in probe.connect_ex.call_args_list],[('127.0.0.1',8000),('127.0.0.1',5173),('::1',8000),('::1',5173)])
        for result in [0,errno.ETIMEDOUT,errno.EHOSTUNREACH]:
            probe.connect_ex.return_value=result
            with patch('socket.socket',return_value=probe),self.assertRaises(SafetyError) as error:assert_application_stopped()
            self.assertEqual(error.exception.code,'OPERATOR_ISOLATION')
        with patch('socket.socket',side_effect=OSError('synthetic network failure')),self.assertRaises(SafetyError):assert_application_stopped()
