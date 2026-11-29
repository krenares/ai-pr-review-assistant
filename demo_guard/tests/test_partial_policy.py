"""Versioned Partial acceptance and three-campaign isolation; entirely synthetic."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
import copy
import json
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from demo_guard import campaigns, core
from demo_guard.result_policy import LOCATION_POLICY, LOCATION_WARNING
from demo_guard.runner import execute, evidence, result_valid
from demo_guard.tests.support import write, seal, FakeRuntime, analysis, observation
from demo_guard.tests.test_campaigns import configured
from demo_guard.tests import test_finding_locations as locations


def opt_in(plan, slot, path='demos/app.py'):
    plan.result_policy=LOCATION_POLICY
    slot['patch_sha256']='f'*64
    plan.data['result_bindings']={str(slot['pr_number']):dict(file_path=path,patch_sha256=slot['patch_sha256'],changed_patch_positions=[2,3])}
    return plan


class ProviderPartialTests(locations.FindingLocationContracts):
    async def test_all_adapters_accept_only_location_uncertainty_under_new_policy(self):
        for provider in ('openai','claude','gemini'):
            for position in (3,2,None,1,4,999):
                with self.subTest(provider=provider,position=position):
                    r,p,s,o=await self.normalized(provider,position,file_path='demos/app.py')
                    opt_in(p,s)
                    result_valid(p,s,r.model_dump(mode='json'),o)
                    self.assertEqual(r.findings[0].diff_line,position if position in (3,2,None) else None)
                    self.assertEqual(r.coverage.partial,position in (1,4,999))

    async def test_adversarial_partial_results_fail_closed_for_each_provider(self):
        for provider in ('openai','claude','gemini'):
            r,p,s,o=await self.normalized(provider,999,file_path='demos/app.py');opt_in(p,s)
            good=r.model_dump(mode='json')
            mutations=[
                lambda a:a['coverage'].update(warnings=['Other warning']),
                lambda a:a['coverage'].update(warnings=[LOCATION_WARNING,'Other warning']),
                lambda a:a['coverage'].update(partial=False),
                lambda a:a['coverage'].update(warnings=[]),
                lambda a:a['coverage'].update(warnings=[LOCATION_WARNING,LOCATION_WARNING]),
                lambda a:a.update(findings=[]),
                lambda a:a['findings'][0].update(diff_line=999),
                lambda a:a['findings'][0].update(diff_line=4),
                lambda a:a['findings'][0].update(diff_line=True),
                lambda a:a['findings'][0].update(diff_line='3'),
                lambda a:a['coverage'].update(total_files=True),
                lambda a:a['coverage'].update(partial='true'),
                lambda a:a['coverage'].update(files_not_retrieved=1),
                lambda a:a['coverage'].update(skipped_files=[dict(file_path='other.py',reason='Unavailable')]),
                lambda a:a['coverage'].update(analyzed_files=['outside.py']),
                lambda a:(a['coverage'].update(analyzed_files=['outside.py']),a['findings'][0].update(file_path='outside.py')),
                lambda a:a['coverage'].update(invented='discard me'),
                lambda a:a['findings'][0].update(untrusted='discard me'),
                lambda a:a['usage'].update(total_tokens=999),
                lambda a:a['usage'].update(input_tokens=99,total_tokens=149),
                lambda a:a['usage'].update(output_tokens='50'),
                lambda a:a.pop('disclaimer'),
            ]
            for i,mutate in enumerate(mutations):
                with self.subTest(provider=provider,vector=i):
                    bad=copy.deepcopy(good);mutate(bad)
                    with self.assertRaises(core.SafetyError):result_valid(p,s,bad,o)
            # Multiple invalid locations yield multiple identical warnings, not a bypass.
            repeated=copy.deepcopy(good);repeated['findings']*=2;repeated['coverage']['warnings']*=2
            result_valid(p,s,repeated,o)
            # Historical policy never opts into Partial acceptance from output fields.
            p.result_policy='strict-v1'
            with self.assertRaises(core.SafetyError):result_valid(p,s,good,o)


    async def test_real_persistence_verifier_preserves_partial_and_checks_every_field(self):
        from uuid import uuid4
        from demo_guard.runtime import Runtime, STORED
        from demo_guard.tests.test_finding_locations import pull_request
        for provider in ('openai','claude','gemini'):
            result,plan,slot,observed=await self.normalized(provider,999,file_path='demos/app.py')
            opt_in(plan,slot);value=result.model_dump(mode='json');result_valid(plan,slot,value,observed)
            slot['request_id']='synthetic-slot';slot['provider']=provider;review_id=uuid4();f=value['findings'][0]
            pr=pull_request();pr.files[0].filename='demos/app.py'
            runtime=Runtime.__new__(Runtime);runtime.prepared={slot['request_id']:(pr,'synthetic payload')}
            saved=SimpleNamespace(id=review_id,repository_owner='krenares',repository_name='ai-pr-review-test-cases',pr_number=18,provider=STORED[provider],requested_model_identifier=slot['model'],model_identifier=value['model'],summary=value['summary'],input_tokens=value['usage']['input_tokens'],output_tokens=value['usage']['output_tokens'],files_analyzed=1,diff_characters_analyzed=slot['diff_characters'],status='completed',is_partial=True,
                findings=[SimpleNamespace(file_path=f['file_path'],severity=f['severity'],category=f['category'],title=f['title'],explanation=f['explanation'],recommendation=f['recommended_fix'],line_number=None)],reviewed_files=[SimpleNamespace(analyzed=True,file_path='demos/app.py')])
            with patch('review_persistence_service.ReviewPersistenceService.get',return_value=saved):
                self.assertTrue(await runtime.verify_saved(slot,value,str(review_id)))
            for field,wrong in [('is_partial',False),('requested_model_identifier','other-model'),('status','failed')]:
                bad=copy.deepcopy(saved);setattr(bad,field,wrong)
                with patch('review_persistence_service.ReviewPersistenceService.get',return_value=bad):
                    self.assertFalse(await runtime.verify_saved(slot,value,str(review_id)))
            for field,wrong in [('line_number',1),('title','Different finding'),('recommendation','Different fix')]:
                bad=copy.deepcopy(saved);setattr(bad.findings[0],field,wrong)
                with patch('review_persistence_service.ReviewPersistenceService.get',return_value=bad):
                    self.assertFalse(await runtime.verify_saved(slot,value,str(review_id)))


@contextmanager
def third():
    with configured() as (root,old,second,a,r):
        async def generate(slot,capture):
            value=await FakeRuntime.generate(r,slot,capture)
            value['disclaimer']='Synthetic review only.'
            if slot==second.slots[1]:value['coverage'].update(partial=True,warnings=[LOCATION_WARNING])
            return value
        r.generate=generate
        yield root,old,second,a,r


class ThirdCampaignTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncio
        asyncio.get_running_loop().set_debug(False)

    async def fixture(self,root,old,second,a,r):
        with self.assertRaises(core.SafetyError):await execute(second,a,lambda _:r,sleep=AsyncMock(),clock=lambda:100)
        specs=tuple(replace(s,executable=False,historical_guard=core.fingerprint()) if s.campaign_id==second.campaign_id else s for s in campaigns.SPECS)
        origins={}
        with patch.object(campaigns,'SPECS',specs):
            for spec in specs:
                state=campaigns.history(spec)
                p=core.Plan(spec.plan_path)
                origins[spec.campaign_id]=dict(plan_sha256=p.hash,evidence_inventory_sha256=state['inventory_sha256'],terminal_event_sha256=state['terminal_hash'],consumed_request_ids=[s['request_id'] for s in p.slots if s['request_id'] in state['stages']],consumed_slots=state['consumed_slots'],held_usd=state['held_usd'],historical_guard_sha256=spec.historical_guard)
        home=root/'demo-review-campaign-v3';home.mkdir(mode=0o700)
        d=dict(campaign_id='demo-review-campaign-v3',schema_version='demo-campaign-planning-2.0',kind='planning_only',status='prepared_not_executable',execution_authorized=False,result_policy=LOCATION_POLICY,
            requests=old.slots[5:],cases=[c for c in old.data['cases'] if c['pr_number']>=18],limits={**old.limits,'max_requests':11,'requests_by_provider':{'openai':3,'claude':3,'gemini':5},'campaign_ceiling_usd':'0.20'},pricing=old.data['pricing'],sdk_versions=core.versions(),origins=origins,
            result_bindings={str(n):dict(file_path='demos/toy.py',patch_sha256='f'*64,changed_patch_positions=[2,3]) for n in range(18,24)},totals=dict(proposed_reservation_holds_usd='0.169',proposed_campaign_ceiling_usd='0.20'))
        path=home/'plan.json';write(path,d);seal(path)
        spec=campaigns.CampaignSpec(d['campaign_id'],path,core.digest(path.read_bytes()),11,'0.169','0.20',(old.campaign_id,second.campaign_id),True)
        return (*specs,spec),path

    async def test_complete_partial_campaign_preserves_history_and_never_replays(self):
        with third() as (root,old,second,a,r):
            specs,path=await self.fixture(root,old,second,a,r)
            before={str(f):f.read_bytes() for p in (old,second) for f in p.directory.rglob('*') if f.is_file()}
            with patch.object(campaigns,'SPECS',specs):
                p=core.Plan(path);co=campaigns.Coordinator(p)
                for s in old.slots[:5]:
                    with self.assertRaises(core.SafetyError):co.verify(s)
                for s in p.slots:co.verify(s)
                for historic in (old,second):
                    j=core.Journal(core.Plan(historic.path));self.assertTrue(j.load()['halted'])
                    for mutation in (lambda:j.reserve(historic.slots[-1]),lambda:j.begin(a),lambda:j.append('finish',None,{})):
                        with self.assertRaises(core.SafetyError):mutation()
                auth=copy.deepcopy(a.data);auth.update(campaign_id=p.campaign_id,plan_path=str(p.path),ledger_directory=str(p.directory/'execution'),plan_sha256=p.hash,guard_sha256=core.fingerprint(),max_requests=11,maximum_usd='0.20',ordered_requests_sha256=core.digest(core.canonical(p.slots)),previous_campaigns_sha256=co.snapshot())
                auth_home=p.directory/'authorizations';auth_home.mkdir(mode=0o700);auth_path=auth_home/'synthetic.json';write(auth_path,auth)
                approval=core.Approval(auth_path,p);runtime=FakeRuntime(p)
                prepare=runtime.prepare
                async def prepared(slot):
                    value=await prepare(slot);value['result_binding']=p.data['result_bindings'][str(slot['pr_number'])];return value
                runtime.prepare=prepared
                async def partial(slot,capture):
                    value=await FakeRuntime.generate(runtime,slot,capture);value['disclaimer']='Synthetic only.'
                    value['findings']=[dict(file_path='demos/toy.py',severity='Medium',category='Bug',title='Synthetic',explanation='Synthetic explanation.',recommended_fix='Synthetic fix.',diff_line=None)]
                    value['coverage'].update(partial=True,warnings=[LOCATION_WARNING]);return value
                runtime.generate=partial
                state=await execute(p,approval,lambda _:runtime,sleep=AsyncMock(),clock=lambda:100)
                self.assertTrue(state['completed']);self.assertEqual(state['held_usd'],'0.169');self.assertEqual(state['outgoing'],11)
                self.assertEqual(len(runtime.saved),11);self.assertEqual(core.Journal(p).load(),state)
                with self.assertRaises(core.SafetyError):await execute(p,approval,lambda _:runtime,sleep=AsyncMock())
                self.assertEqual(len(runtime.generated),11)
                self.assertEqual(before,{str(f):f.read_bytes() for parent in (old,second) for f in parent.directory.rglob('*') if f.is_file()})

    async def test_absent_or_mismatched_input_proof_blocks_before_dispatch(self):
        with third() as (root,old,second,a,r):
            specs,path=await self.fixture(root,old,second,a,r)
            with patch.object(campaigns,'SPECS',specs):
                p=core.Plan(path);runtime=FakeRuntime(p);slot=p.slots[0];value=await runtime.prepare(slot)
                with self.assertRaises(core.SafetyError):evidence(p,slot,value)
                value['result_binding']=p.data['result_bindings'][str(slot['pr_number'])];evidence(p,slot,value)
                value['result_binding']={**value['result_binding'],'changed_patch_positions':[2,4]}
                with self.assertRaises(core.SafetyError):evidence(p,slot,value)
                value['result_binding']=p.data['result_bindings'][str(slot['pr_number'])];value['partial']=True
                with self.assertRaises(core.SafetyError):evidence(p,slot,value)


    async def test_untrusted_partial_halts_without_persistence_next_dispatch_or_replay(self):
        with third() as (root,old,second,a,r):
            specs,path=await self.fixture(root,old,second,a,r)
            with patch.object(campaigns,'SPECS',specs):
                p=core.Plan(path);co=campaigns.Coordinator(p)
                auth=copy.deepcopy(a.data);auth.update(campaign_id=p.campaign_id,plan_path=str(p.path),ledger_directory=str(p.directory/'execution'),plan_sha256=p.hash,guard_sha256=core.fingerprint(),max_requests=11,maximum_usd='0.20',ordered_requests_sha256=core.digest(core.canonical(p.slots)),previous_campaigns_sha256=co.snapshot())
                home=p.directory/'authorizations';home.mkdir(mode=0o700);ap=home/'synthetic.json';write(ap,auth)
                approval=core.Approval(ap,p);runtime=FakeRuntime(p);prepare=runtime.prepare
                async def prepared(slot):
                    value=await prepare(slot);value['result_binding']=p.data['result_bindings'][str(slot['pr_number'])];return value
                runtime.prepare=prepared
                async def invalid(slot,capture):
                    value=await FakeRuntime.generate(runtime,slot,capture);value['disclaimer']='Synthetic only.'
                    value['coverage'].update(partial=True,warnings=[LOCATION_WARNING])
                    return value  # No findings: a location warning is inconsistent.
                runtime.generate=invalid
                with self.assertRaises(core.SafetyError) as caught:await execute(p,approval,lambda _:runtime,sleep=AsyncMock(),clock=lambda:100)
                self.assertEqual(caught.exception.code,'FINDING_LOCATION')
                state=core.Journal(p).load();self.assertTrue(state['halted']);self.assertEqual(state['held_usd'],'0.019')
                self.assertFalse(runtime.saved);self.assertEqual(len(runtime.generated),1)
                with self.assertRaises(core.SafetyError):await execute(p,approval,lambda _:runtime,sleep=AsyncMock())
                self.assertEqual(len(runtime.generated),1)
