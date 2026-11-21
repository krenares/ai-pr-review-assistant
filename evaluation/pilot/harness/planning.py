"""Local-only planning contract, distinct from actual attempt records."""
import json
import subprocess
from .core import ROOT, harness_hash, require


def validate_summary(summary,schema_path='evaluation/pilot/dry_run_summary.schema.json'):
    command = [ROOT / 'backend/.tools/semgrep/bin/python', '-B',
               ROOT / 'evaluation/pilot/harness/validate_record.py',
               ROOT / schema_path]
    result = subprocess.run([str(part) for part in command],
                            input=json.dumps(summary).encode(), capture_output=True,
                            timeout=10, env={'PATH': '/usr/bin:/bin', 'LANG': 'C',
                                             'PYTHONDONTWRITEBYTECODE': '1'})
    require(result.returncode == 0, 'Planning summary schema validation failed')


def dry_run_summary(frozen):
    summary = dict(schema_version='1.0', record_type='planning_summary',
                   execution_status='not_executed', mode='dry-run',
                   cases=list(frozen.cases), jobs=8, paid_requests=0, scans=0,
                   request_reservations=0, reserved_spend_usd='0',
                   dataset_verified=True, harness_hash=harness_hash(),
                   pilot_manifest_hash=frozen.manifest_hash, live_ready=False,
                   reason='Local plan only, not evaluation evidence. Separate scoped approval required.')
    validate_summary(summary)
    return summary
