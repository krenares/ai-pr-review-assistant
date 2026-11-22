"""Disposable, offline closure tests. Never operates on remaining-v1 evidence."""
import asyncio
import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'evaluation/pilot'))
from harness import core, campaign, recovery
from harness.batches import BatchInputs, BatchAuthorization
from harness.core import SafetyError, canonical, digest, read_json, atomic
import test_batches as batches
import test_harness as legacy
import httpx2


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        network = patch.object(socket.socket, 'connect', side_effect=AssertionError('No real network'))
        network.start(); self.addCleanup(network.stop)
        scanner = patch('static_analyzer.run_scanner', side_effect=AssertionError('No real scanner'))
        scanner.start(); self.addCleanup(scanner.stop)
        scratch = ROOT / 'evaluation/.runs'
        scratch.mkdir(mode=0o700, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch, prefix='test-recovery-')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / 'remaining-v1'
        self.directory.mkdir(mode=0o700)
        location = patch.object(campaign, 'CAMPAIGN_DIRECTORY', self.directory)
        location.start(); self.addCleanup(location.stop)
        self.frozen = BatchInputs('remaining-5')
        self.successor = BatchInputs('remaining-6')
        state = dict(schema_version='2.0', campaign_id='remaining-v1',
                     campaign_hash=self.frozen.campaign_hash,
                     harness_hash=recovery.LEGACY_HARNESS_HASH, jobs={}, batches={},
                     github_gets=18, halted=False, last_dispatch_at='2026-11-22T08:21:05+00:00')
        holds = dict(OpenAI='0.004', Anthropic='0.0055', Gemini='0.02625')
        self.auth_data = batches.approval(self.frozen)
        self.auth_data['harness_hash'] = recovery.LEGACY_HARNESS_HASH
        self.original_auth = Path(self.temp.name) / 'historical-authorization.json'
        atomic(self.original_auth, self.auth_data)
        for index in range(1, 6):
            bid = 'remaining-' + str(index)
            frozen = self.frozen if index == 5 else BatchInputs(bid)
            state['batches'][bid] = dict(status='started' if index == 5 else 'completed',
                authorization_hash=digest(canonical(self.auth_data)) if index == 5 else 'b' * 64,
                manifest_hash=frozen.manifest_hash, case_ids=list(frozen.case_ids),
                maximum_usd='0.10', holds=holds.copy(), github_gets=2 if index == 5 else 4)
            d = self.directory / 'batches' / bid
            d.mkdir(parents=True, mode=0o700)
            (self.directory / 'batches').chmod(0o700)
            atomic(d / 'synthetic-evidence.json', dict(synthetic=True))
            for cid in frozen.case_ids:
                for provider in core.ANALYZERS:
                    if index == 5 and provider == 'Semgrep': continue
                    key = cid + '--' + provider
                    uncertain = key == recovery.UNCERTAIN
                    state['jobs'][key] = dict(case_id=cid, analyzer=provider, batch_id=bid,
                        status='dispatching' if uncertain else 'completed',
                        provider_attempts=int(provider != 'Semgrep'),
                        scan_attempts=2 if provider == 'Semgrep' else 0,
                        held_usd=holds.get(provider, '0'), reserved_at='2026-11-22T08:21:05+00:00')
                    if index == 5:
                        atomic(d / (key + '.dispatch.json'), dict(synthetic_hash='a' * 64))
                        if not uncertain:
                            atomic(d / (key + '.result.json'), dict(synthetic=True))
                            atomic(d / (key + '.raw-findings.json'), dict(synthetic=True))
        self.journal = self.directory / 'ledger.json'
        atomic(self.journal, state)
        lock = self.directory / 'execution.lock'; lock.touch(mode=0o600)
        self.state = state
        self.before = {p: p.read_bytes() for p in self.directory.rglob('*') if p.is_file()}
        self.now = datetime.now(timezone.utc)
        self.approval_path = Path(self.temp.name) / 'closure-approval.json'
        self.data = recovery.closure_template(self.frozen, self.directory)
        self.data.update(acknowledgment=recovery.ACK, approval_id='mock-closure-only',
                         operator='Synthetic test operator', reason='Synthetic interrupted request',
                         approved_at_utc=(self.now - timedelta(seconds=1)).isoformat(),
                         expires_at_utc=(self.now + timedelta(hours=1)).isoformat())
        atomic(self.approval_path, self.data)

    def close(self, apply=True):
        return recovery.close_incomplete(self.frozen, self.directory, self.approval_path,
                                        apply=apply, clock=lambda: self.now)

    def closed(self, state=None, clock=None):
        return recovery.verified_closures(self.directory, self.successor,
                                          state or read_json(self.journal), clock=clock)

    def session_six(self, revision=None):
        async def correct(meta): return dict(head_sha=meta['head_sha'], base_sha=meta['base_sha'])
        auth = BatchAuthorization(batches.approval(self.successor), self.successor)
        return campaign.BatchRunner(self.successor, auth, 'mock-six',
            revision_check=revision or correct,
            transports={p: (lambda provider=p: httpx2.MockTransport(
                lambda request: httpx2.Response(200, json=legacy.native(provider)))) for p in core.PROVIDERS},
            scanner=legacy.MockScanner(self.successor), key_loader=lambda p: 'mock-placeholder',
            sleep=AsyncMock())

    def test_default_dry_run_no_writes_or_authority(self):
        before = {p: p.read_bytes() for p in self.directory.rglob('*') if p.is_file()}
        result = self.close(apply=False)
        self.assertFalse(result['event_created'])
        self.assertEqual(result['requests'], 0)
        self.assertEqual(before, {p: p.read_bytes() for p in self.directory.rglob('*') if p.is_file()})
        self.assertEqual(recovery.closure_template(self.frozen, self.directory)['acknowledgment'], '')
        self.assertFalse((self.directory / recovery.EVENT_FILE).exists())

    def test_approval_validation_fail_closed(self):
        mutations = [dict(acknowledgment=''), dict(approval_id=None), dict(operator=''),
                     dict(reason=''), dict(spending_authorized=True), dict(new_requests=1),
                     dict(new_scans=1), dict(new_reservations=1), dict(batch_id='remaining-6'),
                     dict(next_batch_id='remaining-1'), dict(journal_sha256='0'*64),
                     dict(evidence_sha256={}), dict(uncertain_job_sha256={}), dict(unassessed_jobs=[]),
                     dict(campaign_manifest_hash='0'*64), dict(historical_harness_hash='0'*64),
                     dict(replacement_harness_hash='0'*64), dict(extra='not allowed')]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                data = copy.deepcopy(self.data); data.update(mutation); atomic(self.approval_path, data)
                with self.assertRaises(SafetyError): self.close()
                self.assertFalse((self.directory / recovery.EVENT_FILE).exists())
        atomic(self.approval_path, self.data)

    def test_expired_future_and_overlong_approval(self):
        for start, end in [(-7200, -3600), (60, 3600), (-1, 90000)]:
            data = copy.deepcopy(self.data)
            data.update(approved_at_utc=(self.now+timedelta(seconds=start)).isoformat(),
                        expires_at_utc=(self.now+timedelta(seconds=end)).isoformat())
            atomic(self.approval_path, data)
            with self.assertRaises(SafetyError): self.close()

    def test_evidence_and_journal_drift_rejected_before_publication(self):
        evidence = self.directory / 'batches/remaining-5/synthetic-evidence.json'
        evidence.write_text('{}')
        with self.assertRaises(SafetyError): self.close()
        self.assertFalse((self.directory / recovery.EVENT_FILE).exists())
        evidence.write_bytes(self.before[evidence])
        original = self.journal.read_bytes(); self.journal.write_bytes(original + b' ')
        with self.assertRaises(SafetyError): self.close()

    def test_existing_evidence_and_consumption_unchanged(self):
        self.close()
        for p, raw in self.before.items(): self.assertEqual(p.read_bytes(), raw)
        state = read_json(self.journal)
        self.assertEqual(state['jobs'][recovery.UNCERTAIN]['status'], 'dispatching')
        self.assertEqual(state['jobs'][recovery.UNCERTAIN]['held_usd'], '0.02625')
        self.assertEqual(sum(Decimal(j['held_usd']) for j in state['jobs'].values()), Decimal('0.35750'))
        self.assertEqual(sum(Decimal(b['maximum_usd']) for b in state['batches'].values()), Decimal('0.50'))
        self.assertFalse(set(recovery.UNASSESSED) & state['jobs'].keys())
        self.assertEqual(self.closed(), {'remaining-5'})
        self.assertEqual(state['batches']['remaining-5']['status'], 'started')
        self.assertEqual((self.directory/recovery.EVENT_FILE).stat().st_mode & 0o777, 0o600)

    def test_publication_requires_exclusive_lock(self):
        with (self.directory/'execution.lock').open('r+') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(SafetyError): self.close()
        self.assertFalse((self.directory/recovery.EVENT_FILE).exists())

    def test_duplicate_closure_never_overwrites_event(self):
        self.close(); path=self.directory/recovery.EVENT_FILE; raw=path.read_bytes()
        with self.assertRaises(SafetyError): self.close()
        self.assertEqual(path.read_bytes(), raw)

    def test_crash_before_publication_retains_blocking_pending_evidence(self):
        with patch.object(recovery, '_fsync_directory', side_effect=OSError('Mock crash')):
            with self.assertRaises(OSError): self.close()
        self.assertEqual(self.journal.read_bytes(), self.before[self.journal])
        self.assertTrue(list(self.directory.glob(recovery.PENDING_PREFIX+'*')))
        with self.assertRaises(SafetyError): self.close()
        with self.assertRaises(SafetyError): self.closed()

    def test_crash_after_link_still_blocks_and_preserves_journal(self):
        with patch.object(recovery, '_fsync_directory', side_effect=[None, OSError('Mock crash')]):
            with self.assertRaises(OSError): self.close()
        self.assertTrue((self.directory/recovery.EVENT_FILE).exists())
        self.assertEqual(self.journal.read_bytes(), self.before[self.journal])
        with self.assertRaises(SafetyError): self.closed()

    def test_event_tampering_and_missing_event_block_transition(self):
        self.close(); path=self.directory/recovery.EVENT_FILE; original=path.read_bytes()
        for mutation in [dict(approval_sha256='0'*64), dict(effective_state='completed'),
                         dict(journal_utf8='{}'), dict(extra=True)]:
            e=json.loads(original); e.update(mutation); atomic(path,e)
            with self.assertRaises((SafetyError, KeyError)): self.closed()
        path.write_bytes(original)
        path.unlink()
        with self.assertRaises(SafetyError):
            with self.session_six().ledger.locked(): pass

    def test_permissions_and_symlinks_fail_closed(self):
        self.approval_path.chmod(0o644)
        with self.assertRaises(SafetyError): self.close()
        self.approval_path.chmod(0o600)
        self.close(); event=self.directory/recovery.EVENT_FILE
        event.chmod(0o644)
        with self.assertRaises(SafetyError): self.closed()
        event.chmod(0o600); raw=event.read_bytes(); event.unlink()
        elsewhere=Path(self.temp.name)/'elsewhere.json'; elsewhere.write_bytes(raw); elsewhere.chmod(0o600)
        event.symlink_to(elsewhere)
        with self.assertRaises(SafetyError): self.closed()

    def test_terminal_event_survives_approval_expiry_without_reopening(self):
        self.close()
        self.assertEqual(self.closed(clock=lambda:self.now+timedelta(days=2)), {'remaining-5'})

    def test_executable_transition_is_exact_not_a_general_bypass(self):
        with self.assertRaises(SafetyError):
            with self.session_six().ledger.locked(): pass
        self.close()
        with patch.object(core,'harness_hash',return_value='f'*64):
            with self.assertRaises(SafetyError): self.closed()

    def test_closed_batch_cannot_reserve_dispatch_finish_or_complete(self):
        self.close()
        ledger=campaign.CampaignLedger(SimpleNamespace(hash=self.state['batches']['remaining-5']['authorization_hash']),self.frozen)
        with ledger.locked():
            for operation in [ledger.begin_run, lambda:ledger.reserve('TS-01','Semgrep'),
                              lambda:ledger.dispatch(recovery.UNCERTAIN), ledger.github,
                              lambda:ledger.finish(recovery.UNCERTAIN,True), ledger.complete_run]:
                with self.assertRaises(SafetyError): operation()
        self.assertEqual(self.journal.read_bytes(), self.before[self.journal])

    def test_closed_attempt_and_hold_tampering_detected(self):
        self.close()
        for key, value in [('held_usd','0'),('status','completed'),('provider_attempts',0)]:
            state=copy.deepcopy(self.state);state['jobs'][recovery.UNCERTAIN][key]=value
            with self.assertRaises(SafetyError): self.closed(state)
        extra=self.directory/'batches/remaining-5/TS-01--Semgrep.result.json'
        atomic(extra,dict(synthetic=True))
        with self.assertRaises(SafetyError): self.closed()

    def test_batch_six_still_requires_fresh_authorization(self):
        self.close()
        data=batches.approval(self.successor);data['harness_hash']=recovery.LEGACY_HARNESS_HASH
        with self.assertRaises(SafetyError): BatchAuthorization(data,self.successor)
        data=batches.approval(self.successor);data['expires_at_utc']=(self.now-timedelta(seconds=1)).isoformat()
        with self.assertRaises(SafetyError): BatchAuthorization(data,self.successor)
        data=batches.approval(self.successor);data['max_spend_usd']='0.00001'
        with self.assertRaises(SafetyError): BatchAuthorization(data,self.successor)
        with self.assertRaises(SafetyError): BatchAuthorization(self.data,self.successor)

    def test_batch_six_mocked_run_preserves_prior_jobs_and_limits(self):
        self.close(); session=self.session_six();results=asyncio.run(session.run())
        self.assertEqual(len(results),8)
        state=read_json(self.journal)
        for k,v in self.state['jobs'].items():self.assertEqual(state['jobs'][k],v)
        for k,v in self.state['batches'].items():self.assertEqual(state['batches'][k],v)
        self.assertEqual(state['batches']['remaining-6']['status'],'completed')
        self.assertEqual(sum(j['provider_attempts'] for j in state['jobs'].values()),36)
        self.assertEqual(sum(j['scan_attempts'] for j in state['jobs'].values()),20)
        self.assertEqual(sum(Decimal(b['maximum_usd']) for b in state['batches'].values()),Decimal('0.60'))
        self.assertEqual(self.closed(state),{'remaining-5'})
        for p,raw in self.before.items():
            if p != self.journal:self.assertEqual(p.read_bytes(),raw)

    def test_batch_six_revision_drift_remains_fail_closed(self):
        self.close()
        async def wrong(meta):return dict(head_sha='0'*40,base_sha=meta['base_sha'])
        with self.assertRaises(SafetyError):asyncio.run(self.session_six(wrong).run())
        state=read_json(self.journal)
        self.assertTrue(state['halted'])
        self.assertEqual(state['jobs'],self.state['jobs'])

    def test_cli_defaults_and_incompatible_flags_never_execute(self):
        commands=[['--apply-closure'], ['--close-incomplete'],
                  ['--batch','remaining-6','--close-incomplete'],
                  ['--batch','remaining-5','--close-incomplete','--execute']]
        for args in commands:
            p=subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-B',str(ROOT/'evaluation/pilot/run.py'),*args],capture_output=True)
            self.assertNotEqual(p.returncode,0)
        self.assertEqual(self.journal.read_bytes(),self.before[self.journal])


if __name__ == '__main__': unittest.main()
