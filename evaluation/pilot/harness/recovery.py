"""One append-only closure for the historical Batch 5 interruption; no dispatch APIs.

Approval expiry is checked at publication. A committed terminal event is validated
at its recorded publication time, so expiry never reopens a closed batch.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import copy
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile

from . import core
from .core import require, read_json, checked_path, digest, canonical, SafetyError
from .batches import BatchInputs, CAMPAIGN_ID

TARGET = 'remaining-5'
SUCCESSOR = 'remaining-6'
EVENT_FILE = 'incomplete-closure.json'
PENDING_PREFIX = '.recovery-pending-'
LEGACY_HARNESS_HASH = '1abb184e1f3d7661cd6c44638c2bc030c2c4825df853045375d07049960a10cf'
ACK = ('I approve terminal incomplete closure of remaining-5 only; uncertain '
       'requests and reservations stay consumed; this grants no execution or spending authority.')
UNCERTAIN = 'TS-02--Gemini'
UNASSESSED = ['TS-01--Semgrep', 'TS-02--Semgrep']


def _date(value):
    try:
        result = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise SafetyError('Invalid recovery timestamp') from None
    require(result.tzinfo is not None, 'Timezone-aware recovery timestamp required')
    return result


def _now(clock=None):
    return clock() if clock else datetime.now(timezone.utc)


def _private(path, root, directory=False):
    path = Path(path)
    require(path.is_absolute() and path.is_relative_to(root / 'evaluation/.runs'),
            'Recovery storage must be private project-local evidence')
    checked_path(root, str(path.relative_to(root)))
    require(path.is_dir() if directory else path.is_file(), 'Recovery artifact missing')
    require(path.stat().st_mode & 0o077 == 0, 'Recovery permissions unsafe')
    if not directory:
        require(path.stat().st_mode & 0o777 == 0o600, 'Recovery file must have mode 0600')
    for parent in path.parents:
        if parent == root / 'evaluation':
            break
        require(parent.is_dir() and parent.stat().st_mode & 0o077 == 0,
                'Recovery parent permissions unsafe')
    return path


def _pending(directory):
    require(not list(directory.glob(PENDING_PREFIX + '*')),
            'Unfinished recovery publication requires investigation; no overwrite')


def _target(frozen):
    return frozen if frozen.batch_id == TARGET else BatchInputs(TARGET, frozen.root)


def _snapshot(state, frozen):
    # Accounting validation is deliberately separate from executable admission.
    # This helper cannot create reservations or authorize execution.
    from .campaign import CampaignLedger
    checker = object.__new__(CampaignLedger)
    checker.state, checker.frozen = state, frozen
    checker._check_accounting()
    require(state['harness_hash'] == LEGACY_HARNESS_HASH and not state['halted'],
            'Only the pinned historical interruption is supported')
    require(set(state['batches']) == {'remaining-' + str(i) for i in range(1, 6)},
            'Unexpected historical batch inventory')
    require(all(b['status'] == 'completed' for k, b in state['batches'].items() if k != TARGET))
    batch = state['batches'][TARGET]
    require(batch['status'] == 'started' and batch['manifest_hash'] == frozen.manifest_hash)
    require(batch['maximum_usd'] == '0.10' and batch['github_gets'] == 2)
    jobs = {k: j for k, j in state['jobs'].items() if j['batch_id'] == TARGET}
    expected = {c + '--' + p for c in frozen.case_ids for p in core.PROVIDERS}
    require(set(jobs) == expected and not set(UNASSESSED) & state['jobs'].keys())
    require(jobs[UNCERTAIN]['status'] == 'dispatching' and
            jobs[UNCERTAIN]['provider_attempts'] == 1 and
            jobs[UNCERTAIN]['held_usd'] == '0.02625')
    require(all(j['status'] == 'completed' and j['provider_attempts'] == 1
                for k, j in jobs.items() if k != UNCERTAIN))
    require(sum(Decimal(j['held_usd']) for j in jobs.values()) == Decimal('0.07150'))
    require(sum(j['provider_attempts'] for j in state['jobs'].values()) == 30)
    require(sum(j['scan_attempts'] for j in state['jobs'].values()) == 16)
    require(sum(Decimal(j['held_usd']) for j in state['jobs'].values()) == Decimal('0.35750'))
    require(sum(Decimal(b['maximum_usd']) for b in state['batches'].values()) == Decimal('0.50'))


def _inventory(directory, frozen, state):
    root = frozen.root
    files = [p for bid in state['batches'] for p in (directory / 'batches' / bid).rglob('*')
             if p.is_file() or p.is_symlink()]
    require(files, 'Historical evidence missing')
    # Locate only the original authorization by its canonical hash; no dotenv access.
    matches = []
    for p in (root / 'evaluation/.runs').rglob('*-authorization.json'):
        value = read_json(_private(p, root))
        if digest(canonical(value)) == state['batches'][TARGET]['authorization_hash']:
            matches.append(p)
    require(len(matches) == 1, 'Original Batch 5 authorization missing or ambiguous')
    auth = read_json(matches[0])
    require(auth.get('batch_id') == TARGET and auth.get('harness_hash') == LEGACY_HARNESS_HASH
            and auth.get('campaign_manifest_hash') == frozen.campaign_hash
            and auth.get('batch_manifest_hash') == frozen.manifest_hash)
    files.append(matches[0])
    # Preserve any existing launcher/preflight companions, including the empty log.
    prefix = matches[0].name.removesuffix('-authorization.json')
    files.extend(p for p in matches[0].parent.glob(prefix + '-*') if p.is_file())
    target_dir = directory / 'batches' / TARGET
    for cid in frozen.case_ids:
        for provider in core.PROVIDERS:
            stem = cid + '--' + provider
            require((target_dir / (stem + '.dispatch.json')).is_file())
            for suffix in ['.result.json', '.raw-findings.json']:
                require((target_dir / (stem + suffix)).exists() == (stem != UNCERTAIN),
                        'Unexpected saved/uncertain response inventory')
    require(not (target_dir / 'postflight-revisions.json').exists() and
            not (target_dir / 'run-summary.json').exists())
    return {str(p.relative_to(root)): digest(_private(p, root).read_bytes())
            for p in sorted(set(files))}


def _context(directory, frozen):
    frozen = _target(frozen)
    directory = _private(Path(directory), frozen.root, directory=True)
    _pending(directory)
    require(not (directory / EVENT_FILE).exists() and not (directory / EVENT_FILE).is_symlink(),
            'Incomplete closure already exists; no overwrite')
    path = _private(directory / 'ledger.json', frozen.root)
    raw = path.read_bytes()
    state = read_json(path)
    _snapshot(state, frozen)
    return frozen, raw, state, _inventory(directory, frozen, state)


def _base(frozen, raw, state, evidence):
    return dict(schema_version='1.0', action='close_incomplete_batch',
                campaign_id=CAMPAIGN_ID, batch_id=TARGET, next_batch_id=SUCCESSOR,
                campaign_manifest_hash=frozen.campaign_hash,
                batch_manifest_hash=frozen.manifest_hash,
                journal_sha256=digest(raw), evidence_sha256=evidence,
                historical_harness_hash=state['harness_hash'],
                replacement_harness_hash=core.harness_hash(),
                uncertain_job_sha256={UNCERTAIN: digest(canonical(state['jobs'][UNCERTAIN]))},
                unassessed_jobs=UNASSESSED, new_requests=0, new_scans=0,
                new_reservations=0, spending_authorized=False)


def closure_template(frozen, directory):
    frozen, raw, state, evidence = _context(directory, frozen)
    return dict(**_base(frozen, raw, state, evidence), acknowledgment='', approval_id=None,
                operator=None, approved_at_utc=None, expires_at_utc=None, reason=None)


def _validate_approval(data, frozen, raw, state, evidence, clock):
    base = _base(frozen, raw, state, evidence)
    human = {'acknowledgment', 'approval_id', 'operator', 'approved_at_utc', 'expires_at_utc', 'reason'}
    require(isinstance(data, dict) and set(data) == set(base) | human,
            'Unknown/incomplete closure approval fields')
    require(all(canonical(data[k]) == canonical(v) for k, v in base.items()),
            'Closure approval scope/evidence/executable mismatch')
    require(data['acknowledgment'] == ACK, 'Explicit closure approval required')
    require(isinstance(data['approval_id'], str) and
            re.fullmatch(r'[A-Za-z0-9_-]{1,64}', data['approval_id']))
    require(isinstance(data['operator'], str) and 0 < len(data['operator'].strip()) <= 80)
    require(isinstance(data['reason'], str) and 0 < len(data['reason'].strip()) <= 500)
    approved, expires = _date(data['approved_at_utc']), _date(data['expires_at_utc'])
    require(approved <= clock < expires and 0 < (expires - approved).total_seconds() <= 86400,
            'Closure approval expired, future-dated or overlong')
    require(data['historical_harness_hash'] != data['replacement_harness_hash'],
            'Explicit historical-to-current executable transition required')


def verified_closures(directory, frozen, state, clock=None):
    """Read-only admission proof; never rewrite historical journal fields."""
    directory = Path(directory)
    _pending(directory)
    path = directory / EVENT_FILE
    if not path.exists() and not path.is_symlink():
        return set()
    event = read_json(_private(path, frozen.root))
    keys = {'schema_version', 'event_type', 'effective_state', 'closed_at_utc',
            'approval', 'approval_sha256', 'journal_utf8'}
    require(set(event) == keys and event['schema_version'] == '1.0' and
            event['event_type'] == 'incomplete_batch_closed' and
            event['effective_state'] == 'incomplete_closed', 'Malformed closure event')
    target = _target(frozen)
    require(isinstance(event['journal_utf8'], str))
    raw = event['journal_utf8'].encode()
    # Parse via the same duplicate-key-rejecting JSON reader semantics.
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate recovery snapshot key')
            result[key] = value
        return result
    try:
        snapshot = json.loads(raw, object_pairs_hook=unique)
    except ValueError:
        raise SafetyError('Malformed historical snapshot') from None
    _snapshot(snapshot, target)
    approval = event['approval']
    require(digest(canonical(approval)) == event['approval_sha256'])
    closed_at = _date(event['closed_at_utc'])
    require(closed_at <= _now(clock), 'Future closure event')
    _validate_approval(approval, target, raw, snapshot, approval['evidence_sha256'], closed_at)
    require(isinstance(approval['evidence_sha256'], dict) and approval['evidence_sha256'])
    require(_inventory(directory, target, snapshot) == approval['evidence_sha256'],
            'Original evidence inventory/hash mismatch')
    for name, value in approval['evidence_sha256'].items():
        p = checked_path(frozen.root, name)
        require(digest(_private(p, frozen.root).read_bytes()) == value,
                'Protected closure evidence changed')
    # Exact inventory of historical batch directories prevents inserting missing jobs/results.
    historic_files = {str(p.relative_to(frozen.root)) for bid in snapshot['batches']
                      for p in (directory / 'batches' / bid).rglob('*')
                      if p.is_file() or p.is_symlink()}
    expected_files = {name for name in approval['evidence_sha256']
                      if (frozen.root / name).is_relative_to(directory / 'batches')}
    require(historic_files == expected_files, 'Historical batch evidence inventory changed')
    require(set(state['batches']) - set(snapshot['batches']) <= {SUCCESSOR})
    require(state['harness_hash'] == snapshot['harness_hash'] and
            state['campaign_hash'] == snapshot['campaign_hash'])
    for bid, batch in snapshot['batches'].items():
        require(state['batches'].get(bid) == batch, 'Historical batch journal entry changed')
        old_jobs = {k: j for k, j in snapshot['jobs'].items() if j['batch_id'] == bid}
        now_jobs = {k: j for k, j in state['jobs'].items() if j['batch_id'] == bid}
        require(old_jobs == now_jobs, 'Historical request/hold changed')
    if SUCCESSOR not in state['batches']:
        require(state == snapshot, 'Unaccounted journal change after closure')
    return {TARGET}


def _fsync_directory(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _locked_existing(directory, root):
    path = _private(directory / 'execution.lock', root)
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SafetyError('Campaign is active; closure refused') from None
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def close_incomplete(frozen, directory, approval_path, *, apply=False, clock=None):
    """Dry by default. Only an explicit apply publishes a single terminal event."""
    directory = Path(directory)
    approval_path = _private(Path(approval_path).absolute(), frozen.root)
    def validate():
        target, raw, state, evidence = _context(directory, frozen)
        approval = read_json(approval_path)
        _validate_approval(approval, target, raw, state, evidence, _now(clock))
        return target, raw, state, evidence, approval
    target, raw, state, evidence, approval = validate()
    if not apply:
        return dict(mode='dry-run',effective_state='started',closure_would_be_valid=True,
                    requests=0,scans=0,reservations=0,event_created=False)
    with _locked_existing(directory, frozen.root):
        target, raw, state, evidence, approval = validate()
        event = dict(schema_version='1.0',event_type='incomplete_batch_closed',
                     effective_state='incomplete_closed',closed_at_utc=_now(clock).isoformat(),
                     approval=copy.deepcopy(approval),approval_sha256=digest(canonical(approval)),
                     journal_utf8=raw.decode())
        fd, name = tempfile.mkstemp(dir=directory, prefix=PENDING_PREFIX)
        pending = Path(name)
        # Deliberately retain pending evidence on any failure: never silently repair a crash.
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(canonical(event) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        _fsync_directory(directory)
        # Revalidate approval freshness and every original byte immediately before publication.
        _validate_approval(approval, target, raw, state, evidence, _now(clock))
        require(read_json(approval_path) == approval and
                (directory / 'ledger.json').read_bytes() == raw, 'Closure changed before publication')
        for path, value in evidence.items():
            require(digest((frozen.root / path).read_bytes()) == value, 'Evidence changed before closure')
        try:
            os.link(pending, directory / EVENT_FILE, follow_symlinks=False)
        except FileExistsError:
            raise SafetyError('Closure already exists; no overwrite') from None
        _fsync_directory(directory)
        pending.unlink()
        _fsync_directory(directory)
    return dict(mode='applied',effective_state='incomplete_closed',event_created=True,
                event_sha256=digest((directory / EVENT_FILE).read_bytes()),
                journal_unchanged=True,requests=0,scans=0,reservations=0)
