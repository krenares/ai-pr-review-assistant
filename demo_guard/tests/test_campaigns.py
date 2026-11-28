"""Two isolated synthetic campaigns, including an immutable consumed predecessor."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID
import copy
import json
import tempfile
import unittest
from unittest.mock import AsyncMock,patch

from demo_guard import core,campaigns
from demo_guard.runner import execute,cost
from demo_guard.tests.support import plan_file,write,seal,approval,analysis,observation,FakeRuntime


def family(root,uncertain='observed'):
    first=root/'demo-review-campaign-v1';first.mkdir(mode=0o700)
    path=plan_file(first);data=json.loads(path.read_text())
    models=['gpt-6.2-sol','claude-haiku-5-5','gemini-3.5-flash-lite','gpt-6-luna','claude-haiku-5-5','gemini-3.6-flash','gpt-6.2-sol','gemini-3.6-flash','claude-haiku-5-5','gpt-6-luna','gemini-3.6-flash','claude-haiku-5-5','gpt-6-luna','gemini-3.5-flash-lite','claude-haiku-5-5','gemini-3.5-flash-lite']
    prices={'gpt-6.2-sol':('openai','2.00','10.00','2','0.070'),'gpt-6-luna':('openai','0.10','0.50','2','0.004'),
            'claude-haiku-5-5':('claude','0.10','0.50','2','0.004'),'gemini-3.6-flash':('gemini','0.75','3.75','1','0.019'),
            'gemini-3.5-flash-lite':('gemini','0.30','2.50','1','0.011')}
    data['pricing']['models']={m:dict(provider=v[0],input_rate=v[1],output_rate=v[2],reservation_input_cost_multiplier=v[3],reservation_usd=v[4]) for m,v in prices.items()}
    for slot,model in zip(data['requests'],models):slot.update(model=model,returned_model_allowlist=[model],per_request_reservation_ceiling_usd=prices[model][4])
    write(path,data);seal(path);p=core.Plan(path);auth=approval(first/'authorization-synthetic.json',p);j=core.Journal(p)
    with j.locked():
        j.begin(auth)
        for i,slot in enumerate(p.slots[:3]):
            j.reserve(slot)
            if i==2 and uncertain=='reserved':break
            j.append('dispatch',slot['request_id'],{})
            if i==2 and uncertain=='dispatching':break
            j.append('outgoing',slot['request_id'],dict(body_sha256='1'*64,payload_sha256=slot['payload_sha256'],wire_bytes=100))
            if i==2 and uncertain=='outgoing':break
            obs=observation(slot);j.append('observed',slot['request_id'],obs)
            if i==2:break
            j.append('provider_result',slot['request_id'],analysis(slot))
            j.append('completed',slot['request_id'],dict(review_id=str(UUID(int=i+1)),usage=obs['usage'],conservative_usage_cost_usd=cost(p,slot,obs['usage'])))
        j.append('halt',p.slots[2]['request_id'],dict(category='SafetyError'))
    second=root/'demo-review-campaign-v2';second.mkdir(mode=0o700)
    v2=dict(campaign_id='demo-review-campaign-v2',schema_version='demo-campaign-planning-1.0',kind='planning_only',status='blocked_not_executable',execution_authorized=False,
        requests=data['requests'][3:],cases=data['cases'][1:],limits={**data['limits'],'max_requests':13,'requests_by_provider':{'openai':4,'claude':4,'gemini':5},'campaign_ceiling_usd':'0.20'},pricing=data['pricing'],sdk_versions=data['sdk_versions'],
        origin=dict(campaign_id=p.campaign_id,plan_sha256=p.hash,excluded_request_ids=[s['request_id'] for s in p.slots[:3]],evidence_inventory_sha256=core.digest(core.canonical(campaigns.inventory(first))),terminal_event_sha256=j.events[-1]['hash']),
        totals=dict(proposed_reservation_holds_usd='0.177',proposed_campaign_ceiling_usd='0.20'))
    path2=second/'plan.json';write(path2,v2);seal(path2)
    specs=(campaigns.CampaignSpec(p.campaign_id,path,p.hash,16,'0.262','0.30',historical_guard=core.fingerprint()),
           campaigns.CampaignSpec(v2['campaign_id'],path2,core.digest(path2.read_bytes()),13,'0.177','0.20',(p.campaign_id,),True))
    return path,path2,specs

@contextmanager
def configured(uncertain='observed'):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);root.chmod(0o700)
        path,path2,specs=family(root,uncertain)
        with patch.object(campaigns,'SPECS',specs):
            p=core.Plan(path2);directory=p.directory/'authorizations';directory.mkdir(mode=0o700)
            # Explicit synthetic approval bound to this campaign, ordered slots and predecessor snapshot.
            value=dict(scope='execute_demo_campaign',approved=True,operator_confirmed=True,budget_not_invoice_cap_ack=True,exclusive_operator_confirmed=True,application_isolation='normal_services_stopped',exclusive_operator_checked_at=core.stamp(),
                plan_path=str(p.path),ledger_directory=str(p.directory/'execution'),campaign_id=p.campaign_id,plan_sha256=p.hash,guard_sha256=core.fingerprint(),maximum_usd=p.ceiling,max_requests=p.maximum,sdk_versions=core.versions(),pricing_sha256=core.digest(core.canonical(p.data['pricing']['models'])),ordered_requests_sha256=core.digest(core.canonical(p.slots)),previous_campaigns_sha256=campaigns.Coordinator(p).snapshot(),created_at=core.stamp(),expires_at=(core.now()+timedelta(hours=1)).isoformat(),pricing_checked_at=core.stamp())
            auth_path=directory/'authorization.json';write(auth_path,value)
            a=core.Approval(auth_path,p);yield root,core.Plan(path),p,a,FakeRuntime(p)

class CampaignTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncio
        asyncio.get_running_loop().set_debug(False)
    def original_bytes(self,p):return {str(f.relative_to(p.directory)):f.read_bytes() for f in p.directory.rglob('*') if f.is_file()}

    async def test_exact_13_independent_success_preserves_predecessor_and_budget(self):
        with configured() as (_,old,p,a,r):
            before=self.original_bytes(old)
            result=await execute(p,a,lambda _:r,sleep=AsyncMock(),clock=lambda:100)
            self.assertTrue(result['completed']);self.assertEqual(result['consumed_slots'],13)
            self.assertEqual(result['outgoing'],13);self.assertEqual(result['held_usd'],'0.177')
            self.assertEqual(r.generated,[s['request_id'] for s in p.slots]);self.assertEqual(r.saved,r.generated)
            self.assertEqual(before,self.original_bytes(old));self.assertFalse((old.directory/'authorizations').exists())
            with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(len(r.generated),13)
            journal=core.Journal(p);journal.load()
            with self.assertRaises(core.SafetyError):journal.reserve(p.slots[0])
            self.assertEqual(len(list((journal.home/'receipts').iterdir())),13)

    async def test_campaign_one_is_readonly_even_with_new_authorization(self):
        with configured() as (_,old,p,a,r):
            before=self.original_bytes(old);j=core.Journal(old);s=j.load()
            self.assertTrue(s['halted']);self.assertEqual(s['stages']['DEMO-REVIEW-03'],'observed');self.assertEqual(s['held_usd'],'0.085')
            for operation in [lambda:j.append('halt',None,{}),lambda:j.reserve(old.slots[3]),lambda:j.begin(a)]:
                with self.assertRaises(core.SafetyError) as error:operation()
                self.assertEqual(error.exception.code,'CAMPAIGN_READ_ONLY')
            with self.assertRaises(core.SafetyError) as error:await execute(old,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(error.exception.code,'CAMPAIGN_READ_ONLY');self.assertEqual(before,self.original_bytes(old))

    def test_all_consumed_stages_excluded_even_without_saved_review(self):
        for state in ['reserved','dispatching','outgoing','observed']:
            with self.subTest(state=state),configured(state) as (_,old,p,_,_):
                coordinator=campaigns.Coordinator(p)
                for s in old.slots[:3]:
                    with self.assertRaises(core.SafetyError) as error:coordinator.verify(s)
                    self.assertEqual(error.exception.code,'CROSS_CAMPAIGN_DUPLICATE')
                for s in p.slots:coordinator.verify(s)

    def test_exclusion_identity_is_content_bound_not_campaign_or_slot_alias(self):
        with configured() as (_,old,p,_,_):
            slot=old.slots[2];renamed={**slot,'request_id':'DIFFERENT-SLOT','campaign_id':'alias'}
            self.assertEqual(campaigns.identity(slot),campaigns.identity(renamed))
            with self.assertRaises(core.SafetyError):campaigns.Coordinator(p).verify(renamed)
            for key,new in [('provider','openai'),('model','different-model'),('head_sha','0'*40),('base_sha','0'*40),('payload_sha256','0'*64),('pr_number',99)]:
                self.assertNotEqual(campaigns.identity(slot),campaigns.identity({**slot,key:new}))

    def test_wrong_campaign_ledger_plan_order_and_prior_bindings_rejected(self):
        changes=[{'campaign_id':'demo-review-campaign-v1'},{'ledger_directory':'/tmp/wrong-ledger'},
                 {'plan_path':'/tmp/copied-plan.json'},{'plan_sha256':'0'*64},{'ordered_requests_sha256':'0'*64},
                 {'previous_campaigns_sha256':'0'*64},{'maximum_usd':'0.30'},{'max_requests':16}]
        for change in changes:
            with self.subTest(change=change),configured() as (_,old,p,a,_):
                value=json.loads(a.path.read_text());value.update(change);write(a.path,value)
                with self.assertRaises(core.SafetyError):core.Approval(a.path,p)
                self.assertFalse((p.directory/'execution-claim.json').exists())
        with configured() as (_,old,p,a,_):
            with self.assertRaises(core.SafetyError):core.Approval(old.directory/'authorization-synthetic.json',p)

    def test_resealed_manifest_tampering_and_copied_path_fail_closed(self):
        with configured() as (root,old,p,a,r):
            value=json.loads(p.path.read_text());value['requests'].reverse();write(p.path,value);seal(p.path)
            with self.assertRaises(core.SafetyError):core.Plan(p.path)
        with configured() as (root,old,p,a,r):
            copied=root/'copied';copied.mkdir(mode=0o700);path=copied/'plan.json';path.write_bytes(p.path.read_bytes());path.chmod(0o600);seal(path)
            with self.assertRaises(core.SafetyError):core.Plan(path)

    def test_missing_claim_receipt_truncated_or_changed_history_is_never_refunded(self):
        for change in ['claim','receipt','truncated','event','approval','pending']:
            with self.subTest(change=change),configured() as (_,old,p,a,r):
                if change=='claim':(old.directory/'execution-claim.json').unlink()
                elif change=='receipt':next((old.directory/'execution/receipts').glob('*.json')).unlink()
                elif change=='truncated':sorted((old.directory/'execution').glob('*.json'))[-1].unlink()
                elif change=='event':write(old.directory/'execution/000002.json',{'tampered':True})
                elif change=='approval':(old.directory/'authorization-synthetic.json').unlink()
                else:(old.directory/'execution/.pending-interrupted').write_text('synthetic')
                with self.assertRaises((core.SafetyError,FileNotFoundError)):campaigns.Coordinator(p).verify(p.slots[0])
                self.assertFalse((p.directory/'execution-claim.json').exists())

    async def test_uncertain_new_dispatch_stays_consumed_and_cannot_resume(self):
        with configured() as (_,old,p,a,r):
            before=self.original_bytes(old);r.crash=True
            with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
            state=core.Journal(p).load();self.assertEqual(state['outgoing'],1);self.assertEqual(state['held_usd'],'0.004')
            with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(len(r.generated),1);self.assertEqual(before,self.original_bytes(old))

    async def test_shared_lock_blocks_other_runner_before_any_claim(self):
        with configured() as (_,old,p,a,r):
            with campaigns.Coordinator(p).locked():
                with self.assertRaises(core.SafetyError) as error:await execute(p,a,lambda _:self.fail('No runtime'),sleep=AsyncMock())
                self.assertEqual(error.exception.code,'CAMPAIGN_LOCKED')
            self.assertFalse((p.directory/'execution-claim.json').exists())

    async def test_history_changed_after_reservation_stops_before_network(self):
        with configured() as (_,old,p,a,r):
            original=r.recheck
            async def changed(slot):
                await original(slot);(old.directory/'unexpected.json').write_text('{}');(old.directory/'unexpected.json').chmod(0o600)
            r.recheck=changed
            with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertFalse(r.generated);self.assertFalse(r.saved)
            self.assertEqual(core.Journal(p).load()['held_usd'],'0.004')

    def test_dry_run_has_zero_consumption_and_no_shared_lock(self):
        from demo_guard.__main__ import main
        import io
        from contextlib import redirect_stdout
        with configured() as (root,old,p,a,r):
            before=self.original_bytes(old)
            with patch('sys.argv',['demo_guard','--plan',str(p.path)]),redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(),0)
            value=json.loads(output.getvalue());self.assertEqual((value['requests'],value['maximum_usd'],value['reserved_request_ceilings_usd']),(13,'0.20','0.177'))
            self.assertFalse((root/'.demo-guard-campaigns.lock').exists());self.assertFalse((p.directory/'execution-claim.json').exists())
            self.assertEqual(before,self.original_bytes(old))

    def test_unknown_campaign_directory_and_expired_authorization_fail_closed(self):
        with configured() as (root,old,p,a,r):
            (root/'demo-review-campaign-unregistered').mkdir(mode=0o700)
            with self.assertRaises(core.SafetyError):a.validate()
        with configured() as (root,old,p,a,r):
            data=json.loads(a.path.read_text());data['expires_at']=(core.now()-timedelta(seconds=1)).isoformat();write(a.path,data)
            with self.assertRaises(core.SafetyError):core.Approval(a.path,p)

    def test_campaign_two_has_fixed_cap_and_cannot_reserve_a_fourteenth_slot(self):
        with configured() as (_,old,p,a,r):
            self.assertEqual((p.maximum,p.ceiling,p.holds),(13,'0.20','0.177'))
            with self.assertRaises(core.SafetyError):
                bad={**p.data,'limits':{**p.limits,'campaign_ceiling_usd':'0.30'}}
                write(p.path,bad);seal(p.path);core.Plan(p.path)

    async def test_evidence_changed_at_outgoing_aborts_before_delegate(self):
        with configured() as (_,old,p,a,r):
            network=[]
            async def generate(slot,capture):
                (old.directory/'authorization-synthetic.json').unlink()
                capture('outgoing',dict(body_sha256='1'*64,payload_sha256=slot['payload_sha256'],wire_bytes=100))
                network.append('must-not-dispatch')
                raise AssertionError('Unreachable')
            r.generate=generate
            with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertFalse(network);self.assertFalse(r.saved)
            state=core.Journal(p).load();self.assertEqual(state['held_usd'],'0.004');self.assertEqual(state['outgoing'],0)

    def test_historical_expiry_or_new_executable_does_not_reinterpret_consumption(self):
        with configured() as (_,old,p,a,r):
            before=self.original_bytes(old)
            with patch('demo_guard.core.now',return_value=core.now()+timedelta(days=30)),patch('demo_guard.core.fingerprint',return_value='0'*64):
                state=core.Journal(old).load();self.assertEqual(state['held_usd'],'0.085')
                with self.assertRaises(core.SafetyError) as error:campaigns.Coordinator(p).verify(old.slots[2])
                self.assertEqual(error.exception.code,'CROSS_CAMPAIGN_DUPLICATE')
                with self.assertRaises(core.SafetyError):a.validate()
            self.assertEqual(before,self.original_bytes(old))

    def test_cli_requires_explicit_matching_campaign_before_runtime(self):
        from demo_guard.__main__ import main
        from contextlib import redirect_stdout
        import io
        with configured() as (_,old,p,a,r):
            for extra in [[],['--campaign','demo-review-campaign-v1']]:
                with patch('sys.argv',['demo_guard','--plan',str(p.path),'--execute','--authorization',str(a.path),*extra]),patch('demo_guard.runtime.Runtime',side_effect=AssertionError('Runtime forbidden')),redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(main(),1)
                self.assertEqual(json.loads(output.getvalue())['status'],'blocked')
                self.assertFalse((p.directory/'execution-claim.json').exists())

    def test_real_runtime_rejects_unregistered_manifest_before_environment_loading(self):
        from demo_guard.runtime import Runtime
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp,patch('dotenv.load_dotenv') as loader:
            with self.assertRaises(core.SafetyError):Runtime(SimpleNamespace(path=Path(tmp)/'plan.json'))
            loader.assert_not_called()

    def test_oversized_history_is_rejected_before_reading_its_contents(self):
        with configured() as (_,old,p,a,r):
            path=old.directory/'unexpected-large.json'
            with path.open('wb') as stream:stream.truncate(2_000_001)
            path.chmod(0o600)
            original=Path.read_bytes
            def bounded_read(file):
                if file==path:raise AssertionError('Oversized contents must not be read')
                return original(file)
            with patch.object(Path,'read_bytes',bounded_read),self.assertRaises(core.SafetyError) as error:
                campaigns.Coordinator(p).snapshot()
            self.assertEqual(error.exception.code,'CAMPAIGN_HISTORY')

    def test_authorization_directory_must_remain_owner_only(self):
        with configured() as (_,old,p,a,r):
            a.path.parent.chmod(0o755)
            with self.assertRaises(core.SafetyError):a.validate()
            self.assertFalse((p.directory/'execution-claim.json').exists())

    def test_registry_caps_must_agree_with_the_sealed_manifest(self):
        with configured() as (_,old,p,a,r):
            first,second=campaigns.SPECS
            for change in [dict(ceiling='0.30'),dict(maximum=14),dict(holds='0.200')]:
                with self.subTest(change=change),patch.object(campaigns,'SPECS',(first,replace(second,**change))),self.assertRaises(core.SafetyError):
                    core.Plan(p.path)

    def test_unknown_campaign_symlink_alias_is_not_a_registry_entry(self):
        with configured() as (root,old,p,a,r):
            (root/'demo-review-campaign-alias').symlink_to(old.directory,target_is_directory=True)
            with self.assertRaises(core.SafetyError) as error:campaigns.Coordinator(p).snapshot()
            self.assertEqual(error.exception.code,'CAMPAIGN_REGISTRY')

    def test_exclusive_operator_attestation_must_be_fresh_and_exact(self):
        changes=[{'exclusive_operator_confirmed':False},{'application_isolation':'normal_services_running'},
                 {'exclusive_operator_checked_at':(core.now()-timedelta(hours=5)).isoformat()},
                 {'exclusive_operator_checked_at':(core.now()+timedelta(hours=1)).isoformat()}]
        for change in changes:
            with self.subTest(change=change),configured() as (_,old,p,a,r):
                value=json.loads(a.path.read_text());value.update(change);write(a.path,value)
                with self.assertRaises(core.SafetyError) as error:core.Approval(a.path,p)
                self.assertEqual(error.exception.code,'OPERATOR_ISOLATION')
                self.assertFalse((p.directory/'execution-claim.json').exists())

    async def test_listener_or_isolation_loss_at_outgoing_prevents_network(self):
        with configured() as (_,old,p,a,r):
            network=[]
            r.assert_exclusive=lambda:core.require(False,code='OPERATOR_ISOLATION')
            async def generate(slot,capture):
                capture('outgoing',dict(body_sha256='1'*64,payload_sha256=slot['payload_sha256'],wire_bytes=100))
                network.append('forbidden')
            r.generate=generate
            with self.assertRaises(core.SafetyError) as error:await execute(p,a,lambda _:r,sleep=AsyncMock())
            self.assertEqual(error.exception.code,'OPERATOR_ISOLATION');self.assertFalse(network);self.assertFalse(r.saved)
            state=core.Journal(p).load();self.assertEqual(state['held_usd'],'0.004');self.assertEqual(state['outgoing'],0)

    async def test_campaign_two_checks_local_flags_and_isolation_without_normal_api(self):
        from demo_guard.runtime import Runtime
        from types import SimpleNamespace
        with configured() as (_,old,p,a,r):
            runtime=Runtime.__new__(Runtime);runtime.plan=p
            with patch('demo_guard.runtime.os.getenv',return_value='false'),patch('demo_guard.runtime.assert_application_stopped') as isolated,patch('httpx.AsyncClient',side_effect=AssertionError('No normal API dependency')):
                await runtime.ensure_disabled();isolated.assert_called_once()
            with patch('demo_guard.runtime.os.getenv',return_value='true'),self.assertRaises(core.SafetyError):await runtime.ensure_disabled()

    async def test_saved_duplicate_and_stale_revision_stop_registered_campaign(self):
        for failure in ['duplicate','revision']:
            with self.subTest(failure=failure),configured() as (_,old,p,a,r):
                if failure=='duplicate':r.duplicate=True
                else:r.recheck=AsyncMock(side_effect=core.SafetyError('Stale revision',code='INPUT_BINDING'))
                with self.assertRaises(core.SafetyError):await execute(p,a,lambda _:r,sleep=AsyncMock())
                self.assertFalse(r.generated);self.assertFalse(r.saved)

    def test_malformed_authorization_never_creates_execution_state(self):
        for content in ['{','[]','{"scope": "execute_demo_campaign"}']:
            with self.subTest(content=content),configured() as (_,old,p,a,r):
                a.path.write_text(content)
                with self.assertRaises((core.SafetyError,TypeError,KeyError)):core.Approval(a.path,p)
                self.assertFalse((p.directory/'execution-claim.json').exists())
