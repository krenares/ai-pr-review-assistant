"""Offline only: actual SDK serialization with mock HTTP, mock scanner and GH."""
import asyncio
import copy
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,AsyncMock
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'evaluation/pilot'))
from harness import core,adapters,runner
from harness.core import FrozenInputs,Authorization,Ledger,SafetyError,ACK,PROVIDERS,ANALYZERS
from static_analyzer import AnalyzerResult
from static_schemas import StaticFinding
import httpx2


def approval(frozen):
    # Synthetic unit-test prices/attestations only; never current provider prices or real approval.
    now=datetime.now(timezone.utc)
    return dict(acknowledgment=ACK,approval_id='offline-tests-only',dataset_commit=core.FROZEN,pilot_manifest_hash=frozen.manifest_hash,harness_hash=core.harness_hash(),expires_at_utc=(now+timedelta(hours=1)).isoformat(),case_ids=list(core.CASES),analyzers=list(ANALYZERS),limits=frozen.manifest['limits'],max_requests=dict(OpenAI=2,Anthropic=2,Gemini=2,Semgrep=2),models=frozen.manifest['proposed_models'],returned_models={p:[frozen.manifest['proposed_models'][p]] for p in PROVIDERS},sdk_versions=adapters.sdk_versions(),model_access_confirmed=True,billing_bound_confirmed=True,max_spend_usd='1',pricing={p:dict(source={'OpenAI':'https://openai.com/pricing','Anthropic':'https://anthropic.com/pricing','Gemini':'https://ai.google.com/pricing'}[p],verified_at_utc=now.isoformat(),verified=True,model=frozen.manifest['proposed_models'][p],maximum_input_tokens=20000,maximum_input_usd_per_million='1',maximum_output_usd_per_million='1') for p in PROVIDERS})


def finding(path='expression.py'):
    return dict(file_path=path,severity='High',category='Security',title='Synthetic test finding',explanation='A fixed synthetic explanation.',recommended_fix='Use the numeric parser.',diff_line=None)


def native(provider,findings=None):
    review=json.dumps(dict(summary='Synthetic offline review.',findings=[] if findings is None else findings))
    if provider=='OpenAI':
        return dict(id='response_mock',object='response',created_at=0,status='completed',model='gpt-6-luna',error=None,output=[dict(id='msg_mock',type='message',role='assistant',status='completed',content=[dict(type='output_text',text=review,annotations=[])])],usage=dict(input_tokens=100,output_tokens=50,total_tokens=150,input_tokens_details=dict(cached_tokens=0),output_tokens_details=dict(reasoning_tokens=5)))
    if provider=='Anthropic':
        return dict(id='msg_mock',type='message',role='assistant',model='claude-haiku-5-5',content=[dict(type='text',text=review)],stop_reason='end_turn',stop_sequence=None,usage=dict(input_tokens=100,output_tokens=50))
    return dict(candidates=[dict(content=dict(role='model',parts=[dict(text=review)]),finishReason='STOP',index=0)],modelVersion='gemini-3.6-flash',usageMetadata=dict(promptTokenCount=100,candidatesTokenCount=40,thoughtsTokenCount=10,totalTokenCount=150))


class MockScanner:
    version='1.185.0';rules_version='capstone-static-v1'
    def __init__(self,frozen,partial=False):self.rules_hash=frozen.manifest['semgrep']['rule_file_sha256'];self.calls=[];self.partial=partial
    async def scan(self,sources,revision):
        self.calls.append((sources.copy(),revision));path=next(iter(sources))
        result=AnalyzerResult(scanned_files={path})
        if self.partial:result.warnings=['Synthetic coverage warning']
        else:result.findings=[StaticFinding(file_path=path,rule_id='capstone.python.dynamic-eval',severity='High',original_severity='WARNING',message='Synthetic rule finding.',start_line=1,end_line=1,start_column=1,end_column=2,analysis_revision=revision,coverage_status='complete_file')]
        return result


class Base(unittest.TestCase):
    def setUp(self):
        self.network=patch.object(socket.socket,'connect',side_effect=AssertionError('Real network forbidden'));self.network.start();self.addCleanup(self.network.stop)
        self.scans=patch('static_analyzer.run_scanner',side_effect=AssertionError('Real scanner forbidden'));self.scans.start();self.addCleanup(self.scans.stop)
        self.frozen=FrozenInputs()
        parent=ROOT/'evaluation/.runs';parent.mkdir(exist_ok=True,mode=0o700);parent.chmod(0o700)
        self.temp=tempfile.TemporaryDirectory(dir=parent,prefix='test-');self.addCleanup(self.temp.cleanup);self.directory=Path(self.temp.name)/'run'
        self.data=approval(self.frozen);self.auth=Authorization(self.data,self.frozen)
    def session(self,*,data=None,reply=None,status=200,scanner=None):
        auth=Authorization(data,self.frozen) if data else self.auth
        async def revision(meta):return dict(head_sha=meta['head_sha'],base_sha=meta['base_sha'])
        transports={p:(lambda provider=p:httpx2.MockTransport(lambda request:httpx2.Response(status,json=reply(provider) if reply else native(provider)))) for p in PROVIDERS}
        return runner.Runner(self.frozen,auth,self.directory,'offline-test',revision_check=revision,transports=transports,scanner=scanner or MockScanner(self.frozen),key_loader=lambda p:'offline-placeholder',sleep=AsyncMock())
    def run_job(self,cid='PY-02',provider='OpenAI',**kwargs):
        session=self.session(**kwargs)
        with session.ledger.locked():return asyncio.run(session.job(cid,provider))


class FrozenTests(Base):
    def test_correct_cases_models_and_inputs(self):
        self.assertEqual(tuple(self.frozen.cases),('PY-02','TS-03'))
        for c in self.frozen.cases.values():self.assertEqual(len(c['pr']['files']),1);self.assertNotIn('defect',json.loads(c['payload']))
    def test_frozen_revision_drift(self):
        original=core.git_bytes
        with patch.object(core,'git_bytes',side_effect=lambda root,path:b'wrong' if path.endswith('PY-02.json') else original(root,path)):
            with self.assertRaises(SafetyError):FrozenInputs()
    def test_frozen_manifest_drift(self):
        with patch.object(core,'git_bytes',return_value=b'changed'):
            with self.assertRaises(SafetyError):FrozenInputs()
    def test_approval_missing_or_wrong(self):
        for mutation in [{'acknowledgment':'not-approved'},{'dataset_commit':'0'*40},{'pilot_manifest_hash':'0'*64},{'harness_hash':'0'*64},{'models':{}},{'limits':{}},{'returned_models':{}},{'sdk_versions':{}}, {'max_requests':dict(OpenAI=3,Anthropic=2,Gemini=2,Semgrep=2)}]:
            data=copy.deepcopy(self.data);data.update(mutation)
            if 'sdk_versions' in mutation:continue # checked immediately before SDK dispatch
            with self.subTest(mutation=mutation),self.assertRaises(SafetyError):Authorization(data,self.frozen)
    def test_expired_and_overlong_approval(self):
        for dt in [-1,90000]:
            d=copy.deepcopy(self.data);d['expires_at_utc']=(datetime.now(timezone.utc)+timedelta(seconds=dt)).isoformat()
            with self.assertRaises(SafetyError):Authorization(d,self.frozen)
    def test_unknown_pricing_or_budget_refused(self):
        for key,value in [('max_spend_usd','0'),('model_access_confirmed',False),('billing_bound_confirmed',False),('pricing',{})]:
            d=copy.deepcopy(self.data);d[key]=value
            with self.assertRaises(SafetyError):Authorization(d,self.frozen)
    def test_pricing_source_and_invalid_numeric_values(self):
        for value in ['NaN','-1','Infinity']:
            d=copy.deepcopy(self.data);d['max_spend_usd']=value
            with self.assertRaises(SafetyError):Authorization(d,self.frozen)
        d=copy.deepcopy(self.data);d['pricing']['OpenAI']['source']='https://unapproved.invalid/pricing'
        with self.assertRaises(SafetyError):Authorization(d,self.frozen)
    def test_duplicate_json_keys_refused(self):
        path=Path(self.temp.name)/'duplicate.json';path.write_text('{"status":1,"status":2}')
        with self.assertRaises(SafetyError):core.read_json(path)
    def test_insufficient_positive_spending_ceiling(self):
        d=copy.deepcopy(self.data);d['max_spend_usd']='0.001'
        with self.assertRaises(SafetyError):Authorization(d,self.frozen)
    def test_unknown_approval_fields_refused(self):
        d=copy.deepcopy(self.data);d['fallback_model']='not-approved'
        with self.assertRaises(SafetyError):Authorization(d,self.frozen)
    def test_template_has_no_approval_or_credentials(self):
        result=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py'),'--authorization-template'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0);data=json.loads(result.stdout)
        self.assertEqual(data['acknowledgment'],'');self.assertFalse(data['model_access_confirmed'])
        with self.assertRaises(SafetyError):Authorization(data,self.frozen)
    def test_dry_run_and_execute_without_approval_no_network(self):
        for arguments,code in [([],0),(['--execute'],1)]:
            p=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py'),*arguments],capture_output=True,text=True)
            self.assertEqual(p.returncode,code);self.assertNotIn('offline-placeholder',p.stdout+p.stderr)


class PlanningContractTests(Base):
    def test_default_cli_summary_validates_and_cannot_be_an_attempt(self):
        from harness.planning import validate_summary
        process=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py')],capture_output=True,text=True)
        self.assertEqual(process.returncode,0)
        summary=json.loads(process.stdout)
        validate_summary(summary)
        self.assertEqual(summary['record_type'],'planning_summary')
        self.assertEqual(summary['execution_status'],'not_executed')
        self.assertFalse(summary['live_ready'])
        with self.assertRaises(SafetyError):runner.validate_result(summary)

    def test_planning_schema_rejects_execution_claims_or_payloads(self):
        from harness.planning import dry_run_summary,validate_summary
        summary=dry_run_summary(self.frozen)
        for mutation in [{'paid_requests':1},{'scans':1},{'request_reservations':1},
                         {'reserved_spend_usd':'0.01'},{'execution_status':'completed'},
                         {'live_ready':True},{'source_payload':'synthetic'},
                         {'schema_version':'2.0'}]:
            with self.subTest(mutation=mutation),self.assertRaises(SafetyError):
                validate_summary(summary|mutation)

    def test_dry_run_has_no_dispatch_or_ledger_side_effects(self):
        import contextlib,io
        import run as cli
        before=sorted(str(p.relative_to(ROOT/'evaluation/.runs')) for p in (ROOT/'evaluation/.runs').rglob('*'))
        output=io.StringIO()
        forbidden=AssertionError('Dry-run must not execute or reserve')
        with patch.object(sys,'argv',['run.py']),contextlib.redirect_stdout(output), \
             patch.object(core.Ledger,'__init__',side_effect=forbidden), \
             patch.object(core.Ledger,'reserve',side_effect=forbidden), \
             patch.object(runner.Runner,'run',side_effect=forbidden), \
             patch.object(adapters,'ai_review',side_effect=forbidden), \
             patch.object(adapters,'static_review',side_effect=forbidden), \
             patch.object(runner,'live_revision_check',side_effect=forbidden):
            self.assertEqual(cli.main(),0)
        summary=json.loads(output.getvalue())
        self.assertEqual((summary['paid_requests'],summary['scans'],summary['request_reservations']),(0,0,0))
        self.assertEqual(summary['reserved_spend_usd'],'0')
        after=sorted(str(p.relative_to(ROOT/'evaluation/.runs')) for p in (ROOT/'evaluation/.runs').rglob('*'))
        self.assertEqual(before,after)

    def test_actual_attempt_and_summary_contracts_remain_separate(self):
        from harness.planning import validate_summary
        result=self.run_job('TS-03')
        runner.validate_result(result)
        self.assertEqual((result['status'],result['findings']),('completed',[]))
        with self.assertRaises(SafetyError):validate_summary(result)

    def test_failed_and_partial_attempts_are_not_clean_completed_results(self):
        with self.assertRaises(SafetyError):self.run_job(status=429)
        failed=core.read_json(self.directory/'PY-02--OpenAI.result.json')
        runner.validate_result(failed)
        self.assertIsNone(failed['findings'])
        self.assertNotEqual(failed['status'],'completed')
        self.directory=Path(self.temp.name)/'partial-contract'
        partial=self.run_job(reply=lambda p:native(p,[finding('outside.py')]))
        runner.validate_result(partial)
        self.assertEqual(partial['status'],'partial')
        self.assertTrue(partial['coverage']['partial'])


class LedgerTests(Base):
    def test_duplicate_reservation_and_change_run_id(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():
            job=ledger.reserve('PY-02','OpenAI');ledger.dispatch(job);ledger.finish(job,True)
            with self.assertRaises(SafetyError):ledger.reserve('PY-02','OpenAI')
        with Ledger(self.directory,self.auth,self.frozen).locked() as again:
            with self.assertRaises(SafetyError):again.reserve('PY-02','OpenAI')
    def test_crash_reservation_blocks_replay(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():ledger.reserve('PY-02','OpenAI')
        with self.assertRaises(SafetyError),Ledger(self.directory,self.auth,self.frozen).locked():pass
    def test_uncertain_dispatched_request_remains_consumed(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():job=ledger.reserve('PY-02','OpenAI');ledger.dispatch(job)
        value=core.read_json(ledger.path);self.assertEqual(value['jobs'][job]['provider_attempts'],1)
        with self.assertRaises(SafetyError),Ledger(self.directory,self.auth,self.frozen).locked():pass
    def test_second_physical_attempt_refused(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():
            key=ledger.reserve('PY-02','OpenAI');ledger.dispatch(key)
            with self.assertRaises(SafetyError):ledger.dispatch(key)
    def test_scanner_and_github_budget(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():
            key=ledger.reserve('PY-02','Semgrep');ledger.dispatch(key,True);ledger.dispatch(key,True)
            with self.assertRaises(SafetyError):ledger.dispatch(key,True)
            for _ in range(4):ledger.github()
            with self.assertRaises(SafetyError):ledger.github()
    def test_corrupt_ledger_fails_closed(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():ledger.save()
        ledger.path.write_text('not-json')
        with self.assertRaises(SafetyError),ledger.locked():pass
    def test_symlink_and_external_output_refused(self):
        target=Path(self.temp.name)/'alias';target.symlink_to(Path(self.temp.name),target_is_directory=True)
        with self.assertRaises(SafetyError):Ledger(target/'run',self.auth,self.frozen)
        with self.assertRaises(SafetyError):Ledger(Path('/tmp/not-authorized'),self.auth,self.frozen)
        with self.assertRaises(SafetyError):Ledger(ROOT/'evaluation/not-ignored',self.auth,self.frozen)
    def test_missing_ledger_with_results_refused(self):
        self.directory.mkdir();(self.directory/'old.result.json').write_text('{}')
        with self.assertRaises(SafetyError),Ledger(self.directory,self.auth,self.frozen).locked():pass
    def test_lock_excludes_second_process(self):
        ledger=Ledger(self.directory,self.auth,self.frozen)
        with ledger.locked():
            with self.assertRaises(SafetyError),Ledger(self.directory,self.auth,self.frozen).locked():pass
    def test_no_sqlalchemy_or_database_imports(self):
        self.assertNotIn('database',sys.modules);self.assertNotIn('main',sys.modules);self.assertNotIn('sqlalchemy',sys.modules)


class ExecutionTests(Base):
    def test_success_and_actual_wire_hash_for_all_providers(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                result=self.run_job(provider=provider,reply=lambda p:native(p,[finding()]))
                self.assertEqual(result['status'],'completed');self.assertEqual(len(result['findings']),1)
                evidence=core.read_json(self.directory/('PY-02--'+provider+'.dispatch.json'))
                self.assertEqual(evidence['semantic_payload_sha256'],self.frozen.cases['PY-02']['meta']['provider_payload_sha256'])
                self.assertEqual(result['returned_model'],self.data['models'][provider]);self.assertEqual(result['request_accounting']['provider_http_attempts'],1)
    def test_zero_findings_are_not_failure(self):
        result=self.run_job('TS-03');self.assertEqual(result['status'],'completed');self.assertEqual(result['findings'],[])
    def test_partial_and_raw_unfiltered_findings_preserved(self):
        result=self.run_job(reply=lambda p:native(p,[finding('outside.py')]))
        self.assertEqual(result['status'],'partial');self.assertEqual(result['findings'],[])
        raw=core.read_json(self.directory/'PY-02--OpenAI.raw-findings.json');self.assertEqual(raw['review']['findings'][0]['file_path'],'outside.py')
    def test_all_provider_failure_modes_are_single_dispatch_and_unscored(self):
        for provider in PROVIDERS:
            for kind in ['rate_limit','timeout','malformed','missing_usage','output_limit']:
                with self.subTest(provider=provider,kind=kind):
                    self.directory=Path(self.temp.name)/(provider+'-'+kind)
                    s=self.session();calls=[]
                    def respond(request):
                        calls.append(1)
                        if kind=='timeout':raise httpx2.ReadTimeout('Synthetic timeout')
                        if kind=='malformed':return httpx2.Response(200,json={'invalid':'synthetic'})
                        value=native(provider)
                        if kind=='missing_usage':value.pop('usageMetadata' if provider=='Gemini' else 'usage',None)
                        if kind=='output_limit':
                            if provider=='OpenAI':value['status']='incomplete'
                            elif provider=='Anthropic':value['stop_reason']='max_tokens'
                            else:value['candidates'][0]['finishReason']='MAX_TOKENS'
                        return httpx2.Response(429 if kind=='rate_limit' else 200,json=value)
                    s.transports[provider]=lambda:httpx2.MockTransport(respond)
                    with s.ledger.locked(),self.assertRaises(SafetyError):asyncio.run(s.job('PY-02',provider))
                    self.assertEqual(len(calls),1)
                    result=core.read_json(self.directory/('PY-02--'+provider+'.result.json'))
                    self.assertIsNone(result['findings']);self.assertNotIn(result['status'],['completed','partial'])
                    self.assertEqual(result['request_accounting']['provider_http_attempts'],1)
    def test_provider_error_never_retried(self):
        with self.assertRaises(SafetyError):self.run_job(status=429)
        state=core.read_json(self.directory/'ledger.json');self.assertEqual(state['jobs']['PY-02--OpenAI']['provider_attempts'],1);self.assertTrue(state['halted'])
        self.assertIsNone(core.read_json(self.directory/'PY-02--OpenAI.result.json')['findings'])
    def test_missing_usage_fail_closed_and_preserves_safe_raw(self):
        def reply(p):
            value=native(p,[finding()]);value.pop('usage',None);return value
        with self.assertRaises(SafetyError):self.run_job(reply=reply)
        self.assertTrue((self.directory/'PY-02--OpenAI.raw-findings.json').exists())
    def test_wrong_returned_model_refused(self):
        def reply(p):return native(p)|{'model':'unapproved-model'}
        with self.assertRaises(SafetyError):self.run_job(reply=reply)
    def test_malformed_response_not_zero_findings(self):
        with self.assertRaises(SafetyError):self.run_job(reply=lambda p:{'invalid':'synthetic'})
        r=core.read_json(self.directory/'PY-02--OpenAI.result.json');self.assertIsNone(r['findings']);self.assertNotEqual(r['status'],'completed')
    def test_timeout_consumed_without_retry(self):
        s=self.session()
        async def fail(request):raise httpx2.ReadTimeout('synthetic timeout')
        s.transports['OpenAI']=lambda:httpx2.MockTransport(fail)
        with s.ledger.locked(),self.assertRaises(SafetyError):asyncio.run(s.job('PY-02','OpenAI'))
        r=core.read_json(self.directory/'PY-02--OpenAI.result.json');self.assertEqual(r['status'],'timeout');self.assertEqual(r['request_accounting']['provider_http_attempts'],1)
    def test_wire_limits_models_context_and_tools_rejected_before_network(self):
        async def exercise():
            s=self.session()
            with s.ledger.locked():
                job=s.ledger.reserve('PY-02','OpenAI');case=s.frozen.cases['PY-02']
                calls=[]
                def respond(request):calls.append(1);return httpx2.Response(200,json=native('OpenAI'))
                transport=adapters.CaptureTransport('OpenAI',case,s.auth,s.ledger,job,'offline-placeholder',httpx2.MockTransport(respond))
                body=dict(input=[dict(role='user',content=case['payload'].decode())],instructions=adapters.INSTRUCTIONS,model='gpt-6-luna',max_output_tokens=3000,store=False,reasoning=dict(effort='low'),text=dict(format=dict(schema=s.frozen.output_schema)))
                for mutation in [dict(model='wrong'),dict(max_output_tokens=3001),dict(instructions='wrong'),dict(tools=[{}]),dict(previous_response_id='not-approved')]:
                    wrong=body|mutation
                    with self.assertRaises(SafetyError):await transport.handle_async_request(httpx2.Request('POST','https://api.openai.com/v1/responses',json=wrong))
                self.assertEqual(calls,[]);self.assertEqual(s.ledger.state['jobs'][job]['provider_attempts'],0)
        asyncio.run(exercise())
    def test_private_results_permissions(self):
        self.run_job()
        self.assertEqual(self.directory.stat().st_mode & 0o777,0o700)
        for path in self.directory.glob('*.json'):self.assertEqual(path.stat().st_mode & 0o777,0o600)
    def test_payload_mutation_blocked_before_dispatch(self):
        s=self.session();s.frozen.cases['PY-02']['payload']=b'changed'
        with s.ledger.locked(),self.assertRaises(SafetyError):asyncio.run(s.job('PY-02','OpenAI'))
        self.assertEqual(core.read_json(self.directory/'ledger.json')['jobs']['PY-02--OpenAI']['provider_attempts'],0)
    def test_sdk_configuration_drift_blocked(self):
        d=copy.deepcopy(self.data);d['sdk_versions']={}
        with self.assertRaises(SafetyError):self.run_job(data=d)
    def test_source_and_rule_metadata_for_scanner_head_and_baseline(self):
        scanner=MockScanner(self.frozen);r=self.run_job(provider='Semgrep',scanner=scanner)
        self.assertEqual(len(scanner.calls),2);self.assertEqual([f['revision_side'] for f in r['findings']],['head','baseline'])
        self.assertEqual(r['engine_version'],'1.185.0');self.assertEqual(r['request_accounting']['semgrep_scan_subprocesses'],2)
    def test_partial_scanner_coverage(self):
        r=self.run_job(provider='Semgrep',scanner=MockScanner(self.frozen,True));self.assertEqual(r['status'],'partial');self.assertEqual(r['coverage']['status'],'partial')
    def test_zero_scanner_findings(self):
        scanner=MockScanner(self.frozen)
        async def empty(sources,revision):return AnalyzerResult(scanned_files=set(sources))
        scanner.scan=empty;r=self.run_job(provider='Semgrep',scanner=scanner);self.assertEqual(r['findings'],[])
    def test_sensitive_structured_output_not_written(self):
        with self.assertRaises(SafetyError):self.run_job(reply=lambda p:native(p)|{'output':[dict(type='message',content=[dict(type='output_text',text=json.dumps(dict(summary='offline-placeholder',findings=[])))])]})
        for p in self.directory.glob('*.json'):self.assertNotIn('offline-placeholder',p.read_text())
    def test_gemini_thinking_not_double_counted(self):
        r=self.run_job(provider='Gemini');self.assertEqual(r['usage']['output_tokens'],50);self.assertEqual(r['usage']['thinking_tokens'],10);self.assertEqual(r['usage']['response_tokens'],40)
    def test_unavailable_scanner_not_a_clean_result(self):
        scanner=MockScanner(self.frozen)
        async def unavailable(sources,revision):return AnalyzerResult(error_files=set(sources),warnings=['Synthetic parser failure'])
        scanner.scan=unavailable
        with self.assertRaises(SafetyError):self.run_job(provider='Semgrep',scanner=scanner)
        result=core.read_json(self.directory/'PY-02--Semgrep.result.json');self.assertIsNone(result['findings'])
    def test_static_input_mutation_blocked(self):
        s=self.session();s.frozen.cases['PY-02']['static']['head_files']['expression.py']='changed'
        with s.ledger.locked(),self.assertRaises(SafetyError):asyncio.run(s.job('PY-02','Semgrep'))
        self.assertEqual(core.read_json(self.directory/'ledger.json')['jobs']['PY-02--Semgrep']['scan_attempts'],0)
    def test_max_tokens_not_zero_findings(self):
        with self.assertRaises(SafetyError):self.run_job(reply=lambda p:native(p)|{'status':'incomplete'})
        self.assertIsNone(core.read_json(self.directory/'PY-02--OpenAI.result.json')['findings'])
    def test_inconsistent_usage_fails_closed(self):
        def reply(p):
            value=native(p);value['usage']['total_tokens']=100;return value
        with self.assertRaises(SafetyError):self.run_job(reply=reply)
    def test_postflight_revision_drift_halts(self):
        s=self.session();calls=[]
        async def revision(meta):
            calls.append(1)
            return dict(head_sha=meta['head_sha'] if len(calls)<=2 else '0'*40,base_sha=meta['base_sha'])
        s.revision_check=revision
        with self.assertRaises(SafetyError):asyncio.run(s.run())
        state=core.read_json(self.directory/'ledger.json');self.assertTrue(state['halted']);self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),6)
    def test_missing_credentials_blocks_before_revision_reads(self):
        s=self.session();s.key_loader=lambda p:'';s.revision_check=AsyncMock()
        with self.assertRaises(SafetyError):asyncio.run(s.run())
        self.assertFalse((self.directory/'ledger.json').exists());s.revision_check.assert_not_awaited()
    def test_baseline_scanner_failure_preserves_head_raw(self):
        scanner=MockScanner(self.frozen);original=scanner.scan;count=[]
        async def fail(sources,revision):
            count.append(1)
            if len(count)==2:raise RuntimeError('Synthetic scanner failure')
            return await original(sources,revision)
        scanner.scan=fail
        with self.assertRaises(SafetyError):self.run_job(provider='Semgrep',scanner=scanner)
        raw=core.read_json(self.directory/'PY-02--Semgrep.raw-findings.json');self.assertEqual(len(raw['findings']),1)
        self.assertIsNone(core.read_json(self.directory/'PY-02--Semgrep.result.json')['findings'])
    def test_full_mocked_eight_job_run_and_six_request_cap(self):
        s=self.session();results=asyncio.run(s.run());self.assertEqual(len(results),8)
        summary=core.read_json(self.directory/'run-summary.json');self.assertEqual(summary['provider_requests'],6);self.assertEqual(summary['scanner_invocations'],4);self.assertEqual(summary['github_gets'],4)
        with self.assertRaises(SafetyError):asyncio.run(self.session().run())
    def test_revision_drift_prevents_any_analyzer(self):
        s=self.session();s.revision_check=AsyncMock(return_value=dict(head_sha='0'*40,base_sha='0'*40))
        with self.assertRaises(SafetyError):asyncio.run(s.run())
        self.assertEqual(core.read_json(self.directory/'ledger.json')['jobs'],{})

if __name__=='__main__':unittest.main()
