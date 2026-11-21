"""Only mocked provider/GitHub/scanner execution; never real campaign reservations."""
import asyncio
import copy
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,AsyncMock
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'evaluation/pilot'))
from harness import core,adapters,runner,batches,campaign
from harness.core import SafetyError,require,read_json,atomic
from harness.batches import BatchInputs,BatchAuthorization,BATCH_IDS,BATCH_ACK,authorization_template
from harness.campaign import CampaignLedger,BatchRunner
import test_harness as legacy
import httpx2


def approval(frozen):
    data=authorization_template(frozen);now=datetime.now(timezone.utc)
    data.update(acknowledgment=BATCH_ACK,approval_id='mock-tests-only',expires_at_utc=(now+timedelta(hours=1)).isoformat(),model_access_confirmed=True,billing_bound_confirmed=True,max_spend_usd='0.10',returned_models={p:[frozen.manifest['proposed_models'][p]] for p in core.PROVIDERS},pricing={p:dict(source={'OpenAI':'https://developers.openai.com/pricing','Anthropic':'https://platform.claude.com/pricing','Gemini':'https://aistudio.google.com/pricing'}[p],verified_at_utc=now.isoformat(),verified=True,model=frozen.manifest['proposed_models'][p],maximum_input_tokens=20000,maximum_input_usd_per_million='0.01',maximum_output_usd_per_million='0.01') for p in core.PROVIDERS})
    return data


class BatchBase(unittest.TestCase):
    def setUp(self):
        self.network=patch.object(socket.socket,'connect',side_effect=AssertionError('Real network forbidden'));self.network.start();self.addCleanup(self.network.stop)
        self.scanner=patch('static_analyzer.run_scanner',side_effect=AssertionError('Real scanner forbidden'));self.scanner.start();self.addCleanup(self.scanner.stop)
        base=ROOT/'evaluation/.runs';base.mkdir(mode=0o700,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base,prefix='test-batches-');self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)/'remaining-v1'
        self.location=patch.object(campaign,'CAMPAIGN_DIRECTORY',self.directory);self.location.start();self.addCleanup(self.location.stop)
        self.frozen=BatchInputs('remaining-1');self.data=approval(self.frozen)
    def session(self,batch='remaining-1',reply=None,status=200,revision=None):
        frozen=self.frozen if batch==self.frozen.batch_id else BatchInputs(batch)
        data=self.data if batch==self.frozen.batch_id else approval(frozen)
        auth=BatchAuthorization(data,frozen)
        async def scoped_revision(meta):return dict(head_sha=meta['head_sha'],base_sha=meta['base_sha'])
        transports={p:(lambda provider=p:httpx2.MockTransport(lambda request:httpx2.Response(status,json=reply(provider) if reply else legacy.native(provider)))) for p in core.PROVIDERS}
        return BatchRunner(frozen,auth,'mock-run',revision_check=revision or scoped_revision,transports=transports,scanner=legacy.MockScanner(frozen),key_loader=lambda p:'mock-placeholder',sleep=AsyncMock())
    def one_job(self,provider='OpenAI',reply=None,status=200):
        s=self.session(reply=reply,status=status)
        with s.ledger.locked():s.ledger.begin_run();return asyncio.run(s.job(s.frozen.case_ids[0],provider))


class InputTests(BatchBase):
    def test_six_batch_maps_and_all_language_source_hashes(self):
        seen=set();languages=set()
        for bid in BATCH_IDS:
            f=BatchInputs(bid);self.assertEqual(tuple(f.cases),tuple(f.batch['case_ids']))
            for cid,c in f.cases.items():
                self.assertNotIn(cid,seen);seen.add(cid);languages.add(c['language'])
                original=next(row for row in f.dataset['cases'] if row['case_id']==cid)
                self.assertEqual(c['meta']['pr_number'],original['publication']['pr_number'])
                for side,key in [('head','head_files'),('baseline','baseline_files')]:
                    self.assertEqual(core.digest(next(iter(c['static'][key].values())).encode()),original['fixtures'][side+'_sha256'])
                self.assertEqual(core.digest(c['pr']['files'][0]['patch'].encode()),original['publication']['github_patch_sha256'])
                self.assertNotIn('defect',json.loads(c['payload']))
        self.assertEqual(len(seen),12);self.assertEqual(languages,{'Python','JavaScript','TypeScript','Java','C#'})
    def test_unknown_and_pilot_cases_rejected(self):
        for bid in ['all','remaining-7','pilot-1']:
            with self.assertRaises(SafetyError):BatchInputs(bid)
        s=self.session()
        with s.ledger.locked():
            s.ledger.begin_run()
            for cid in ['PY-01','PY-02','TS-03','CS-02']:
                with self.assertRaises(SafetyError):s.ledger.reserve(cid,'OpenAI')
    def test_source_and_seal_drift_fail_closed(self):
        with patch.object(batches,'read_json',return_value={}):
            with self.assertRaises(SafetyError):BatchInputs('remaining-1')
        with patch.object(batches,'pinned',return_value=b'{}'):
            with self.assertRaises((SafetyError,KeyError)):BatchInputs('remaining-1')
    def test_schema_symlink_refused_before_read(self):
        fake=Path(self.temp.name)/'schema-root';(fake/'evaluation/batches').mkdir(parents=True)
        target=fake/'safe.json';target.write_text('{}')
        (fake/'evaluation/batches/run_result.schema.json').symlink_to(target)
        original=batches.checked_path
        def checked(root,path):
            return original(fake if path=='evaluation/batches/run_result.schema.json' else root,path)
        with patch.object(batches,'checked_path',side_effect=checked),self.assertRaises(SafetyError):BatchInputs('remaining-1')
    def test_schema_rejects_wrong_batch_case_and_v1(self):
        s=self.session();r=runner.new_record(s.frozen,s.frozen.case_ids[0],'OpenAI','mock')
        runner.validate_result(r,ROOT,s.frozen.schema_path)
        with self.assertRaises(SafetyError):runner.validate_result(r)
        r['batch_id']='remaining-2'
        with self.assertRaises(SafetyError):runner.validate_result(r,ROOT,s.frozen.schema_path)
    def test_frozen_adapter_labels_all_languages(self):
        for bid in BATCH_IDS:
            f=BatchInputs(bid)
            for c in f.cases.values():
                result=asyncio.run(adapters.FrozenSource(c).fetch(c['meta']['pr_url']))
                self.assertEqual({v.language for v in result.files},{c['language']})


class AuthorizationTests(BatchBase):
    def test_batch_and_revision_binding(self):
        for mutation in [{'batch_id':'remaining-2'},{'case_ids':['CS-02','CS-03']},{'revision_bindings':{}},{'batch_manifest_hash':'0'*64},{'campaign_manifest_hash':'0'*64},{'harness_hash':'0'*64},{'research_plan_commit':'0'*40},{'models':{}},{'sdk_versions':{}},{'returned_models':{}}]:
            d=copy.deepcopy(self.data);d.update(mutation)
            with self.subTest(mutation=mutation),self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
    def test_invalid_expired_or_stale_authorization(self):
        for offset in [-1,90000]:
            d=copy.deepcopy(self.data);d['expires_at_utc']=(datetime.now(timezone.utc)+timedelta(seconds=offset)).isoformat()
            with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
        d=copy.deepcopy(self.data);d['pricing']['OpenAI']['verified_at_utc']=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
    def test_missing_attestations_and_template_blocked(self):
        with self.assertRaises(SafetyError):BatchAuthorization(authorization_template(self.frozen),self.frozen)
        for key in ['model_access_confirmed','billing_bound_confirmed']:
            d=copy.deepcopy(self.data);d[key]=False
            with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
    def test_financial_and_request_ceiling(self):
        for amount in ['0','0.101','NaN','0.00001']:
            d=copy.deepcopy(self.data);d['max_spend_usd']=amount
            with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
        d=copy.deepcopy(self.data);d['max_requests']['OpenAI']=3
        with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
    def test_mutated_valid_authorization_is_not_silently_rebound(self):
        auth=BatchAuthorization(self.data,self.frozen)
        auth.data['approval_id']='changed-after-validation'
        with self.assertRaises(SafetyError):auth.validate_dispatch()
    def test_unlisted_provider_and_future_prices_rejected(self):
        d=copy.deepcopy(self.data);d['returned_models']['Other']=['not-approved']
        with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
        d=copy.deepcopy(self.data);d['pricing']['OpenAI']['verified_at_utc']=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
        with self.assertRaises(SafetyError):BatchAuthorization(d,self.frozen)
    def test_pricing_refreshed_before_dispatch(self):
        auth=BatchAuthorization(self.data,self.frozen)
        auth.data['pricing']['OpenAI']['verified_at_utc']=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        with self.assertRaises(SafetyError):auth.validate_dispatch()


class JournalTests(BatchBase):
    def test_duplicate_and_run_id_replay_rejected(self):
        s=self.session();asyncio.run(s.run())
        s2=self.session();s2.run_id='new-run-id'
        with self.assertRaises(SafetyError):asyncio.run(s2.run())
        state=read_json(self.directory/'ledger.json');self.assertEqual(len(state['jobs']),8)
    def test_completed_batch_then_second_batch_preserves_consumption(self):
        first=self.session();asyncio.run(first.run())
        first_state=read_json(self.directory/'ledger.json');first_jobs=copy.deepcopy(first_state['jobs'])
        second=self.session('remaining-2');asyncio.run(second.run())
        state=read_json(self.directory/'ledger.json')
        self.assertEqual(len(state['jobs']),16)
        self.assertTrue(all(state['jobs'][key]==value for key,value in first_jobs.items()))
        self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),12)
    def test_crash_reservation_blocks_every_later_batch(self):
        s=self.session()
        with s.ledger.locked():s.ledger.begin_run();s.ledger.reserve(s.frozen.case_ids[0],'OpenAI')
        with self.assertRaises(SafetyError):asyncio.run(self.session('remaining-2').run())
        state=read_json(self.directory/'ledger.json');self.assertEqual(len(state['jobs']),1)
    def test_uncertain_dispatch_never_recycled(self):
        s=self.session()
        with s.ledger.locked():
            s.ledger.begin_run();key=s.ledger.reserve(s.frozen.case_ids[0],'OpenAI');s.ledger.dispatch(key)
        state=read_json(self.directory/'ledger.json');self.assertEqual(state['jobs'][key]['provider_attempts'],1)
        with self.assertRaises(SafetyError):asyncio.run(self.session().run())
    def test_repeated_physical_dispatch_and_extra_scans_refused(self):
        s=self.session()
        with s.ledger.locked():
            s.ledger.begin_run();key=s.ledger.reserve(s.frozen.case_ids[0],'OpenAI');s.ledger.dispatch(key)
            with self.assertRaises(SafetyError):s.ledger.dispatch(key)
            scan=s.ledger.reserve(s.frozen.case_ids[0],'Semgrep');s.ledger.dispatch(scan,True);s.ledger.dispatch(scan,True)
            with self.assertRaises(SafetyError):s.ledger.dispatch(scan,True)
    def test_budget_exhaustion_and_corrupt_counts_rejected(self):
        s=self.session()
        with s.ledger.locked():
            s.ledger.begin_run();key=s.ledger.reserve(s.frozen.case_ids[0],'OpenAI')
            original=copy.deepcopy(s.ledger.state)
            for mutation in ['hold','count','foreign_case','global_budget']:
                s.ledger.state=copy.deepcopy(original)
                if mutation=='hold':s.ledger.state['jobs'][key]['held_usd']='1'
                elif mutation=='count':s.ledger.state['jobs'][key]['provider_attempts']=2
                elif mutation=='foreign_case':s.ledger.state['jobs'][key]['case_id']='CS-01'
                else:s.ledger.state['batches']['remaining-1']['maximum_usd']='0.61'
                with self.subTest(mutation=mutation),self.assertRaises(SafetyError):s.ledger.check()
    def test_private_permissions_and_symlink_failure(self):
        self.directory.mkdir(mode=0o755)
        with self.assertRaises(SafetyError):self.session()
    def test_missing_journal_from_existing_results_blocks(self):
        s=self.session();(self.directory/'orphan.json').write_text('{}')
        with self.assertRaises(SafetyError):asyncio.run(s.run())
    def test_lock_excludes_concurrent_batch(self):
        s=self.session()
        with s.ledger.locked():
            with self.assertRaises(SafetyError),self.session('remaining-2').ledger.locked():pass


class ExecutionTests(BatchBase):
    def test_all_six_batches_mocked_results_schema_and_limits(self):
        for bid in BATCH_IDS:
            s=self.session(bid);rows=asyncio.run(s.run())
            self.assertEqual(len(rows),8)
            for r in rows:
                self.assertIn(r['case_id'],s.frozen.case_ids);self.assertEqual(r['schema_version'],'2.0')
                runner.validate_result(r,ROOT,s.frozen.schema_path)
                self.assertEqual(r['status'],'completed')
        state=read_json(self.directory/'ledger.json')
        self.assertEqual(len(state['batches']),6);self.assertEqual(len(state['jobs']),48)
        self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),36)
        self.assertEqual(sum(j['scan_attempts'] for j in state['jobs'].values()),24)
        self.assertLessEqual(sum(Decimal(j['held_usd']) for j in state['jobs'].values()),Decimal('0.60'))
    def test_revision_drift_stops_before_reservations(self):
        async def wrong(meta):return dict(head_sha='0'*40,base_sha=meta['base_sha'])
        s=self.session(revision=wrong)
        with self.assertRaises(SafetyError):asyncio.run(s.run())
        self.assertEqual(read_json(self.directory/'ledger.json')['jobs'],{})
    def test_model_mismatch_keeps_hold_and_stops(self):
        def wrong(provider):
            value=legacy.native(provider);value['model']='unexpected-model';return value
        with self.assertRaises(SafetyError):self.one_job(reply=wrong)
        state=read_json(self.directory/'ledger.json');self.assertTrue(state['halted'])
        self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),1)
    def test_provider_failures_usage_and_incomplete_are_not_clean(self):
        for provider in core.PROVIDERS:
            for kind in ['malformed','missing_usage','invalid_usage','quota','incomplete']:
                with self.subTest(provider=provider,kind=kind):
                    sub=Path(self.temp.name)/(provider+'-'+kind)
                    with patch.object(campaign,'CAMPAIGN_DIRECTORY',sub):
                        def reply(p):
                            value=legacy.native(p)
                            if kind=='malformed':return {'invalid':'mock'}
                            if kind=='missing_usage':value.pop('usageMetadata' if p=='Gemini' else 'usage')
                            if kind=='invalid_usage':
                                if p=='Gemini':value['usageMetadata']['promptTokenCount']=-1
                                else:value['usage']['input_tokens']=-1
                            if kind=='incomplete':
                                if p=='OpenAI':value['status']='incomplete'
                                elif p=='Anthropic':value['stop_reason']='max_tokens'
                                else:value['candidates'][0]['finishReason']='MAX_TOKENS'
                            return value
                        with self.assertRaises(SafetyError):self.one_job(provider,reply,status=429 if kind=='quota' else 200)
                        state=read_json(sub/'ledger.json');self.assertTrue(state['halted'])
                        self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),1)
                        result=read_json(sub/'batches/remaining-1'/f'{self.frozen.case_ids[0]}--{provider}.result.json')
                        self.assertIsNone(result['findings']);self.assertNotEqual(result['status'],'completed')
    def test_timeout_no_retry(self):
        s=self.session()
        def timeout(request):raise httpx2.ReadTimeout('Mock only')
        s.transports['OpenAI']=lambda:httpx2.MockTransport(timeout)
        with s.ledger.locked():
            s.ledger.begin_run()
            with self.assertRaises(SafetyError):asyncio.run(s.job(s.frozen.case_ids[0],'OpenAI'))
        state=read_json(self.directory/'ledger.json');self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),1)
    def test_no_database_or_production_application_import(self):
        for name in ['database','main','sqlalchemy','review_persistence_service','static_persistence_service']:self.assertNotIn(name,sys.modules)


class CLITests(BatchBase):
    def test_dry_runs_no_network_scanner_or_storage_and_invalid_approval(self):
        before=sorted(p.relative_to(ROOT/'evaluation/.runs').as_posix() for p in (ROOT/'evaluation/.runs').rglob('*'))
        for bid in BATCH_IDS:
            process=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py'),'--batch',bid],capture_output=True,text=True)
            self.assertEqual(process.returncode,0);summary=json.loads(process.stdout)
            self.assertEqual(summary['cases'],BatchInputs(bid).batch['case_ids'])
            self.assertEqual((summary['paid_requests'],summary['scans'],summary['request_reservations']),(0,0,0))
            self.assertFalse(summary['live_ready'])
        after=sorted(p.relative_to(ROOT/'evaluation/.runs').as_posix() for p in (ROOT/'evaluation/.runs').rglob('*'))
        self.assertEqual(before,after)
        process=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py'),'--batch','remaining-1','--execute'],capture_output=True)
        self.assertEqual(process.returncode,1);self.assertFalse(self.directory.exists())
    def test_pilot_evidence_read_only(self):
        base=ROOT/'evaluation/.runs/pilot-1'
        if not base.exists():return  # Clean checkouts must not require private results.
        before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*') if p.is_file()}
        for bid in BATCH_IDS:BatchInputs(bid)
        after={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*') if p.is_file()}
        self.assertEqual(before,after)
