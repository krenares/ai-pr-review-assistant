import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,AsyncMock
from demo_guard import core
from demo_guard.runner import execute,cost,evidence
from demo_guard.tests.support import plan_file,approval,write,seal,FakeRuntime

class GuardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.path=plan_file(self.root);self.plan=core.Plan(self.path)
        self.auth=approval(self.root/'approval.json',self.plan);self.runtime=FakeRuntime(self.plan)
    async def asyncSetUp(self):asyncio.get_running_loop().set_debug(False)
    async def run_guard(self):return await execute(self.plan,self.auth,lambda _:self.runtime,sleep=AsyncMock(),clock=lambda:100)
    async def fails(self):
        with self.assertRaises(core.SafetyError):await self.run_guard()
    def journal(self):
        j=core.Journal(self.plan);j.load();return j

    async def test_success_16_serial_persisted_exact_ceiling_no_flag_changes(self):
        flags={k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')}
        result=await self.run_guard()
        self.assertTrue(result['completed']);self.assertEqual(result['outgoing'],16)
        self.assertEqual(core.money(result['held_usd']),core.money('0.262'))
        self.assertEqual(self.runtime.generated,self.runtime.saved)
        self.assertEqual(len(set(self.runtime.generated)),16);self.assertTrue(self.runtime.closed)
        self.assertEqual(flags,{k:v for k,v in os.environ.items() if k.endswith('_ANALYSIS_ENABLED')})
        self.assertTrue(self.journal().check()['completed'])

    async def test_existing_review_stops_before_reservation_or_provider(self):
        self.runtime.duplicate=True;await self.fails()
        self.assertFalse(self.runtime.generated);self.assertEqual(self.journal().check()['held_usd'],'0')
        self.assertTrue(self.runtime.closed)
    async def test_source_revision_mismatch_never_dispatches(self):
        self.runtime.drift=True;await self.fails();self.assertFalse(self.runtime.generated)
        self.assertEqual(self.journal().check()['held_usd'],'0')
    async def test_payload_mismatch_never_dispatches(self):
        original=self.runtime.prepare
        async def bad(s):v=await original(s);v['payload_sha256']='0'*64;return v
        self.runtime.prepare=bad;await self.fails();self.assertFalse(self.runtime.generated)
    async def test_partial_input_never_dispatches(self):
        original=self.runtime.prepare
        async def bad(s):v=await original(s);v['partial']=True;return v
        self.runtime.prepare=bad;await self.fails();self.assertFalse(self.runtime.generated)
    async def test_readiness_failure_stops_without_provider(self):
        self.runtime.invalid_ready=True;await self.fails();self.assertFalse(self.runtime.generated)
    async def test_persistence_failure_consumes_attempt_and_hold(self):
        self.runtime.persist_failure=True;await self.fails()
        self.assertEqual(len(self.runtime.generated),1);self.assertFalse(self.runtime.saved)
        state=self.journal().check();self.assertTrue(state['halted']);self.assertEqual(core.money(state['held_usd']),core.money('0.010'))
        self.assertEqual(state['outgoing'],1);self.assertTrue(self.runtime.closed)
        await self.fails();self.assertEqual(len(self.runtime.generated),1)
    async def test_saved_verification_failure_does_not_retry_or_delete_record(self):
        self.runtime.verify_failure=True;await self.fails()
        self.assertEqual(len(self.runtime.saved),1);self.assertEqual(len(self.runtime.generated),1)
    async def test_wrong_returned_model_stops_before_persistence(self):
        self.runtime.wrong_model=True;await self.fails();self.assertEqual(len(self.runtime.generated),1);self.assertFalse(self.runtime.saved)
    async def test_missing_usage_not_free_and_holds_not_refunded(self):
        self.runtime.bad_usage=True;await self.fails()
        self.assertEqual(core.money(self.journal().check()['held_usd']),core.money('0.010'));self.assertFalse(self.runtime.saved)
    async def test_partial_response_blocks_persistence(self):
        original=self.runtime.generate
        async def bad(s,c):r=await original(s,c);r['coverage']['partial']=True;return r
        self.runtime.generate=bad;await self.fails();self.assertFalse(self.runtime.saved)
    async def test_timeout_ambiguous_dispatch_consumed_no_retry(self):
        async def timeout(s,c):
            self.runtime.generated.append(s['request_id'])
            c('outgoing',dict(body_sha256='1'*64,payload_sha256=s['payload_sha256'],wire_bytes=4000))
            raise TimeoutError('private provider diagnostic')
        self.runtime.generate=timeout;await self.fails();await self.fails()
        self.assertEqual(len(self.runtime.generated),1);j=self.journal()
        self.assertTrue(j.check()['halted']);self.assertNotIn('private provider diagnostic',str(j.events))
    async def test_crash_after_outgoing_is_consumed_and_cleanup_runs(self):
        self.runtime.crash=True;await self.fails();await self.fails()
        self.assertEqual(len(self.runtime.generated),1);self.assertTrue(self.runtime.closed)
        self.assertEqual(self.journal().check()['outgoing'],1)
    async def test_completed_campaign_cannot_be_replayed(self):
        await self.run_guard();await self.fails();self.assertEqual(len(self.runtime.generated),16)
    async def test_live_approval_expiry_before_outgoing_blocks_call(self):
        original=self.runtime.recheck
        async def expire(s):
            await original(s)
            data=json.loads(self.auth.path.read_text());data['expires_at']=(core.now()-timedelta(seconds=1)).isoformat();write(self.auth.path,data)
        self.runtime.recheck=expire;await self.fails();self.assertFalse(self.runtime.generated)
    async def test_no_concurrent_dispatch_and_cooldown_waits(self):
        sleep=AsyncMock()
        await execute(self.plan,self.auth,lambda _:self.runtime,sleep=sleep,clock=lambda:100)
        self.assertEqual(sleep.await_count,15);self.assertTrue(all(call.args==(15,) for call in sleep.await_args_list))
    async def test_duplicate_appearing_after_generation_blocks_persistence(self):
        original=self.runtime.generate
        async def generate(s,c):r=await original(s,c);self.runtime.duplicate=True;return r
        self.runtime.generate=generate;await self.fails();self.assertFalse(self.runtime.saved)
    async def test_second_outgoing_event_is_rejected_before_second_network(self):
        original=self.runtime.generate
        async def twice(s,c):
            r=await original(s,c);c('outgoing',dict(body_sha256='2'*64,payload_sha256=s['payload_sha256'],wire_bytes=4000));return r
        self.runtime.generate=twice;await self.fails();self.assertEqual(self.journal().check()['outgoing'],1)
    async def test_lock_contention_prevents_runtime_initialization(self):
        with core.Journal(self.plan).locked():
            with self.assertRaises(core.SafetyError):await execute(self.plan,self.auth,lambda _:self.fail('No runtime'),sleep=AsyncMock())
    async def test_crash_after_claim_before_start_prevents_any_replay(self):
        j=core.Journal(self.plan)
        original=core.publish
        def crash(path,value):
            if path==j.claim:return original(path,value)
            raise OSError('synthetic publication interruption')
        with j.locked(),patch.object(core,'publish',side_effect=crash):
            with self.assertRaises(OSError):j.begin(self.auth)
        await self.fails();self.assertFalse(self.runtime.generated)
    async def test_fsync_failure_before_dispatch_stops_no_provider(self):
        with patch('demo_guard.core.fsync_dir',side_effect=OSError('synthetic disk failure')):
            await self.fails()
        self.assertFalse(self.runtime.generated);await self.fails()
    async def test_tampered_event_fails_closed(self):
        await self.run_guard();j=self.journal();p=j.home/'000002.json';v=json.loads(p.read_text());v['data']['hold_usd']='0';write(p,v)
        with self.assertRaises(core.SafetyError):j.load()
    async def test_truncated_journal_detected_by_consumption_receipts(self):
        self.runtime.persist_failure=True;await self.fails();j=self.journal()
        for p in j.home.glob('*.json'):
            if int(p.stem)>1:p.unlink()
        with self.assertRaises(core.SafetyError):j.load()
        await self.fails();self.assertEqual(len(self.runtime.generated),1)
    async def test_pending_or_foreign_artifacts_not_repaired(self):
        await self.run_guard();j=self.journal();(j.home/'.pending-crash').write_text('synthetic')
        with self.assertRaises(core.SafetyError):j.load()
    async def test_plan_mutated_in_memory_or_disk_blocks(self):
        self.plan.data['limits']['max_retries']=1;await self.fails();self.assertFalse(self.runtime.generated)
    async def test_symlinks_and_insecure_plan_permissions_rejected(self):
        self.path.chmod(0o644)
        with self.assertRaises(core.SafetyError):core.Plan(self.path)
        self.path.chmod(0o600);link=self.root/'link.json';link.symlink_to(self.path)
        with self.assertRaises(core.SafetyError):core.Plan(link)
    async def test_approval_missing_expired_model_and_budget_changes_rejected(self):
        for change in [dict(approved=False),dict(expires_at=(core.now()-timedelta(seconds=1)).isoformat()),dict(maximum_usd='1.00'),dict(plan_sha256='0'*64),dict(guard_sha256='0'*64),dict(pricing_checked_at=(core.now()-timedelta(days=2)).isoformat())]:
            data=json.loads(self.auth.path.read_text());data.update(change);path=self.root/'invalid.json';write(path,data)
            with self.assertRaises(core.SafetyError):core.Approval(path,self.plan)
    async def test_overspend_and_invalid_usage_rejected(self):
        slot=self.plan.slots[0]
        for u in [dict(input_tokens=10001,output_tokens=1,total_tokens=10002),dict(input_tokens=1,output_tokens=3001,total_tokens=3002),dict(input_tokens=True,output_tokens=1,total_tokens=2),dict(input_tokens=1,output_tokens=2,total_tokens=99),None]:
            with self.assertRaises(core.SafetyError):cost(self.plan,slot,u)
    async def test_changed_aggregate_ceiling_rejected(self):
        data=json.loads(self.path.read_text());data['limits']['campaign_ceiling_usd']='0.31';write(self.path,data);seal(self.path)
        with self.assertRaises(core.SafetyError):core.Plan(self.path)
    async def test_changed_slot_model_cannot_silently_use_fallback(self):
        data=json.loads(self.path.read_text());data['requests'][0]['model']='unapproved';write(self.path,data);seal(self.path)
        with self.assertRaises(core.SafetyError):core.Plan(self.path)
    async def test_dry_run_zero_network_database_reservations_and_flags(self):
        before={str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        from demo_guard.__main__ import main
        with patch.object(sys,'argv',['demo_guard','--plan',str(self.path)]),patch('demo_guard.runtime.Runtime',side_effect=AssertionError('No runtime')):
            self.assertEqual(main(),0)
        after={str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before,after);self.assertFalse((self.root/'execution-claim.json').exists())


    async def test_expiry_during_response_preserves_observed_usage_and_stops(self):
        original=self.runtime.generate
        async def generate(s,c):
            def intercept(kind,data):
                if kind=='observed':
                    approval_data=json.loads(self.auth.path.read_text())
                    approval_data['expires_at']=(core.now()-timedelta(seconds=1)).isoformat()
                    write(self.auth.path,approval_data)
                c(kind,data)
            return await original(s,intercept)
        self.runtime.generate=generate
        await self.fails()
        j=self.journal()
        observed=[e for e in j.events if e['kind']=='observed']
        self.assertEqual(len(observed),1)
        self.assertEqual(observed[0]['data']['usage']['input_tokens'],20)
        self.assertFalse(self.runtime.saved)
        self.assertEqual(j.check()['unresolved_slots'],['DEMO-REVIEW-01'])

    async def test_copied_plan_cannot_reuse_approval_or_real_runtime(self):
        target=self.root/'copy';target.mkdir(mode=0o700)
        copy=target/'plan.json';copy.write_bytes(self.path.read_bytes());copy.chmod(0o600);seal(copy)
        copied=core.Plan(copy)
        with self.assertRaises(core.SafetyError):core.Approval(self.auth.path,copied)
        from demo_guard.runtime import Runtime
        with self.assertRaises(core.SafetyError):Runtime(copied)
        self.assertFalse((target/'execution-claim.json').exists())

    async def test_expiry_after_storage_preflight_blocks_persistence(self):
        checks=0
        original=self.runtime.check_ready
        async def ready(s):
            nonlocal checks
            checks+=1
            await original(s)
            if checks==3:
                data=json.loads(self.auth.path.read_text())
                data['expires_at']=(core.now()-timedelta(seconds=1)).isoformat()
                write(self.auth.path,data)
        self.runtime.check_ready=ready
        await self.fails()
        self.assertEqual(len(self.runtime.generated),1)
        self.assertFalse(self.runtime.saved)
        self.assertTrue(any(e['kind']=='observed' for e in self.journal().events))
