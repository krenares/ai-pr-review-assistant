"""Offline schema/hash/integrity validation. No providers, database or scanners."""
from pathlib import Path
from collections import Counter
import copy
import difflib
import hashlib
import json
import re
from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[2]
E = ROOT / 'evaluation'
def read(path): return json.loads(path.read_text())
def sha(raw): return hashlib.sha256(raw).hexdigest()
def main():
    c, g = read(E / 'cases.json'), read(E / 'ground_truth.json')
    r = read(E / 'verification/results.json')
    for doc, key in [(c, 'cases'), (g, 'ground_truth')]:
        Draft202012Validator.check_schema(doc['record_schema'])
        for record in doc[key]: Draft202012Validator(doc['record_schema']).validate(record)
    ids = {x['case_id'] for x in c['cases']}
    assert len(ids) == 15 and ids == {x['case_id'] for x in g['ground_truth']} == set(r['cases'])
    numbers = []
    for language in ['Python', 'JavaScript', 'TypeScript', 'Java', 'C#']:
        assert Counter(x['classification'] for x in c['cases'] if x['language'] == language) == {'defect': 2, 'clean_control': 1}
    assert (r['tests_run'], r['passed'], r['skipped'], r['failures'], r['errors']) == (21, 21, 0, 0, 0)
    for truth in g['ground_truth']:
        assert truth['human_approval']['status'] == 'Approved' and truth['human_approval']['independent_review_confirmed'] is False
        assert len(truth['defects']) == truth['expected_primary_defect_count'] == (truth['classification'] == 'defect')
    for case in c['cases']:
        assert r['cases'][case['case_id']]['status'] == 'passed'
        if case['case_id'] == 'PY-01':
            pilot = read(E / 'verification/pilot_evidence.json')
            assert case['immutable_head_sha'] == pilot['head_commit_sha'] and case['immutable_baseline_sha'] == pilot['merge_base_sha']
            numbers.append(1)
            continue
        pub = case['publication']; numbers.append(pub['pr_number'])
        assert pub['draft_state'] and pub['changed_files'] == 1 and pub['pr_state'] == 'open'
        assert pub['base_commit_sha'] == pub['merge_base_sha'] == case['immutable_baseline_sha'] and pub['head_commit_sha'] == case['immutable_head_sha']
        sources = {}
        for side in ['baseline', 'head']:
            raw = (ROOT / case['fixtures'][side + '_path']).read_bytes(); sources[side] = raw.decode()
            assert sha(raw) == case['fixtures'][side + '_sha256'] == pub[side + '_source_sha256'] == r['cases'][case['case_id']]['source_sha256'][side]
            blob = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
            assert blob == pub[side + '_blob_sha']
        patch = ''.join(difflib.unified_diff(sources['baseline'].splitlines(True), sources['head'].splitlines(True), fromfile=case['source_files'][0], tofile=case['source_files'][0])).encode()
        assert sha(patch) == case['fixtures']['diff_sha256'] == pub['canonical_diff_sha256']
    assert len(set(numbers)) == 15 and len(list((E / 'fixtures').glob('*/*/*'))) == 28
    assert sha((ROOT / c['analyzer_snapshot']['rule_file']).read_bytes()) == c['analyzer_snapshot']['rule_file_sha256']
    m = read(E / 'pilot/pilot_manifest.json')
    assert m['paid_calls_executed'] == m['static_jobs_executed'] == 0
    assert [x['case_id'] for x in m['cases']] == ['PY-02', 'TS-03']
    assert m['maximum_paid_provider_requests'] == 6 and m['maximum_semgrep_scan_subprocesses'] == 4
    assert sha((E / 'cases.json').read_bytes()) == m['dataset_manifest_sha256']
    assert sha((E / 'ground_truth.json').read_bytes()) == m['ground_truth_sha256']
    for path_key, hash_key in [('instruction_path','instruction_sha256'),('output_schema_path','output_schema_sha256')]:
        assert sha((ROOT / m[path_key]).read_bytes()) == m[hash_key]
    for case in m['cases']:
        original = next(x for x in c['cases'] if x['case_id'] == case['case_id'])
        assert case['head_sha'] == original['immutable_head_sha'] and case['base_sha'] == original['immutable_baseline_sha']
        for prefix in ['snapshot', 'provider_payload', 'static_input']:
            assert sha((ROOT / case[prefix + '_path']).read_bytes()) == case[prefix + '_sha256']
        payload = read(ROOT / case['provider_payload_path'])
        assert set(payload) == {'repository', 'number', 'files'} and len(payload['files']) == 1
        assert sha(payload['files'][0]['patch'].encode()) == case['github_patch_sha256']
        static = read(ROOT / case['static_input_path'])
        for side, source_key in [('head','head_files'),('baseline','baseline_files')]:
            source = static[source_key][case['source_files'][0]].encode()
            assert sha(source) == case[side + '_source_sha256']
    schema = read(E / 'pilot/run_result.schema.json'); Draft202012Validator.check_schema(schema)
    Draft202012Validator.check_schema(read(E / 'pilot/provider_output.schema.json'))
    assert sha((E / 'pilot/run_result.schema.json').read_bytes()) == m['result_schema_sha256']
    # In-memory schema test vectors only; never written as real benchmark outputs.
    x = m['cases'][0]
    example = dict(schema_version='1.0',run_id='schema-test-only',job_id='schema-test-only',case_id='PY-02',analyzer='OpenAI',attempt=1,dataset_commit=m['application_milestone_commit'],dataset_manifest_sha256=m['dataset_manifest_sha256'],ground_truth_sha256=m['ground_truth_sha256'],pr_url=x['pr_url'],expected_head_sha=x['head_sha'],expected_base_sha=x['base_sha'],analyzed_head_sha=None,analyzed_baseline_sha=None,input_snapshot_sha256=None,provider_payload_sha256=None,instruction_sha256=None,output_schema_sha256=None,sdk_versions={},requested_model=None,returned_model=None,engine_version=None,rules_sha256=None,status='planned',revision_binding='not_verified',finding_surface='application_service_output',summary=None,findings=None,coverage=dict(status='not_run',analyzed_paths=[],skipped_files=[],baseline_status='not_run',partial=None,warnings=[],declared_service_coverage=None),timing=dict(started_at_utc=None,ended_at_utc=None,duration_seconds=None),usage=dict(source='unavailable',input_tokens=None,output_tokens=None,response_tokens=None,thinking_tokens=None,total_tokens=None,cached_input_tokens=None,cache_creation_input_tokens=None,output_includes_thinking=None,notes='Schema test only'),cost=dict(status='unavailable',estimate=None,currency=None,pricing_source=None,pricing_as_of=None,calculation_notes='Schema test only'),request_accounting=dict(reserved_before_dispatch=False,provider_http_attempts=0,semgrep_scan_subprocesses=0,github_gets=0,provider_request_id=None,automatic_retries=0),safe_error=None,adjudication=dict(status='not_reviewed',reviewer=None,matches=[],notes='Schema test only'))
    v = Draft202012Validator(schema); v.validate(example)
    complete = copy.deepcopy(example); complete.update(status='completed',findings=[],analyzed_head_sha=x['head_sha'],input_snapshot_sha256=x['snapshot_sha256'],revision_binding='verified_frozen_replay_with_transport_capture'); v.validate(complete)
    for mutation in [dict(status='failed',findings=[]),dict(status='completed',findings=[]),dict(attempt=2),dict(request_accounting={**example['request_accounting'],'provider_http_attempts':2}),dict(cost={**example['cost'],'status':'verified_estimate','estimate':1})]:
        bad = copy.deepcopy(example); bad.update(mutation)
        assert list(v.iter_errors(bad)), 'Invalid schema test vector was accepted'
    for path in E.rglob('*.md'):
        for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)',path.read_text()):
            if '://' not in link:
                target=link.split('#',1)[0]; assert not target or (path.parent/target).exists()
    print('PASS: 15 cases, 28 fixtures, 21 recorded tests, owner approval, publication/source/diff/rule hashes.')
    print('PASS: dataset/provider/result schemas, sealed pilot artifacts and positive/negative format test vectors.')
    print('Pilot status: not executed. No providers, scanners, database or network used by this validator.')
if __name__ == '__main__': main()
