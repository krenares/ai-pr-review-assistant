"""Sealed remaining-case profiles and selected-batch authorization; no network."""
import copy
import difflib
import hashlib
import json
import subprocess
from pathlib import Path
from . import core
from .core import ROOT, FROZEN, FrozenInputs, Authorization, require, read_json, checked_path, digest, canonical, money

PLAN_COMMIT = '3e01d1bd49013a3a089c863d05bce8b14f86c51f'
CAMPAIGN_ID = 'remaining-v1'
BATCH_IDS = tuple('remaining-'+str(i) for i in range(1,7))
BATCH_ACK = 'I explicitly authorize only this selected bounded benchmark batch; owner attestations are not successful authentication or independent expert validation.'


def pinned(root, path, commit=PLAN_COMMIT):
    raw=checked_path(root,path).read_bytes()
    result=subprocess.run(['git','-C',str(root),'show',commit+':'+path],capture_output=True)
    require(result.returncode==0 and result.stdout==raw,'Pinned research artifact drift')
    return raw


def build_case(row, pilot):
    """Reconstruct the exact published patch and source replay from frozen files."""
    pub=row['publication'];path=row['source_files'][0]
    require(len(row['source_files'])==1 and pub['changed_files']==1 and pub['draft_state'] and pub['pr_state']=='open')
    require(pub['head_commit_sha']==row['immutable_head_sha'] and pub['base_commit_sha']==pub['merge_base_sha']==row['immutable_baseline_sha'])
    source={}
    for side in ['baseline','head']:
        raw=pilot.bytes(row['fixtures'][side+'_path'])
        require(digest(raw)==row['fixtures'][side+'_sha256']==pub[side+'_source_sha256'],'Frozen source hash mismatch')
        require(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==pub[side+'_blob_sha'])
        source[side]=raw.decode()
    canonical_diff=''.join(difflib.unified_diff(source['baseline'].splitlines(True),source['head'].splitlines(True),fromfile=path,tofile=path)).encode()
    require(digest(canonical_diff)==row['fixtures']['diff_sha256']==pub['canonical_diff_sha256'])
    command=['git','diff','--no-index','--no-ext-diff','--no-textconv','--no-color','--unified=3','--',str(pilot.root/row['fixtures']['baseline_path']),str(pilot.root/row['fixtures']['head_path'])]
    result=subprocess.run(command,capture_output=True)
    require(result.returncode==1,'Expected bounded local source diff')
    lines=result.stdout.decode().splitlines();start=next(i for i,line in enumerate(lines) if line.startswith('@@'))
    candidates=['\n'.join(canonical_diff.decode().splitlines()[2:]),'\n'.join(lines[start:])]
    matches=[candidate for candidate in candidates if digest(candidate.encode())==pub['github_patch_sha256']]
    require(bool(matches),'No exact frozen published patch reconstruction')
    patch=matches[0]
    require(digest(patch.encode())==pub['github_patch_sha256'] and 0<len(patch)<=3000,'Published patch reconstruction mismatch')
    # Omitted descriptive metadata is deliberately empty, never invented as a live observation.
    pr=dict(repository=pub['repository'],number=pub['pr_number'],title='',description=None,author='',state='open',source_branch=pub['head_ref'],target_branch=pub['base_ref'],changed_files=1,additions=sum(line.startswith('+') for line in lines[start:]),deletions=sum(line.startswith('-') for line in lines[start:]),files=[dict(filename=path,status='modified',additions=sum(line.startswith('+') for line in lines[start:]),deletions=sum(line.startswith('-') for line in lines[start:]),patch=patch,patch_status='available')],files_omitted=0,incomplete=False,warnings=[])
    require(pub['repository']=='krenares/ai-pr-review-test-cases' and row['pr_url']==f'https://github.com/{pub["repository"]}/pull/{pr["number"]}')
    payload=json.dumps(dict(repository=pr['repository'],number=pr['number'],files=[dict(file_path=path,patch=patch)]),ensure_ascii=False).encode()
    static=dict(head_sha=pub['head_commit_sha'],baseline_sha=pub['merge_base_sha'],head_files={path:source['head']},baseline_files={path:source['baseline']})
    snapshot=dict(kind='frozen_local_replay',case_id=row['case_id'],head_sha=pub['head_commit_sha'],base_sha=pub['base_commit_sha'],merge_base_sha=pub['merge_base_sha'],normalized_pr=pr)
    meta=dict(case_id=row['case_id'],pr_url=row['pr_url'],pr_number=pr['number'],head_sha=pub['head_commit_sha'],base_sha=pub['base_commit_sha'],merge_base_sha=pub['merge_base_sha'],source_files=[path],snapshot_sha256=digest(canonical(snapshot)+b'\n'),provider_payload_sha256=digest(payload),static_input_sha256=digest(canonical(static)+b'\n'),canonical_diff_sha256=digest(canonical_diff),github_patch_sha256=digest(patch.encode()),baseline_source_sha256=digest(source['baseline'].encode()),head_source_sha256=digest(source['head'].encode()))
    return dict(meta=meta,pr=pr,payload=payload,static=static,language=row['language'])


class BatchInputs:
    plan_commit=PLAN_COMMIT
    campaign_id=CAMPAIGN_ID
    schema_path='evaluation/batches/run_result.schema.json'
    def __init__(self,batch_id,root=ROOT):
        require(batch_id in BATCH_IDS,'Unknown batch; select exactly one predefined batch')
        self.root=Path(root);self.batch_id=batch_id
        pilot=FrozenInputs(self.root)
        plan_raw=pinned(self.root,'evaluation/reports/remaining-benchmark-plan.json')
        self.plan=json.loads(plan_raw)
        require(self.plan['execution_authorized'] is False and self.plan['future_metrics'] is None)
        self.batch=next(b for b in self.plan['batches'] if b['batch_id']==batch_id)
        self.case_ids=tuple(self.batch['case_ids']);require(len(self.case_ids)==2)
        self.all_cases={row['case_id']:build_case(row,pilot) for row in pilot.dataset['cases'] if row['case_id'] in self.plan['remaining_case_ids']}
        require(len(self.all_cases)==12 and not {'PY-01','PY-02','TS-03'} & self.all_cases.keys())
        require([b['batch_id'] for b in self.plan['batches']]==list(BATCH_IDS))
        flattened=[cid for b in self.plan['batches'] for cid in b['case_ids']]
        require(len(flattened)==len(set(flattened))==12 and set(flattened)==set(self.all_cases))
        seal=read_json(checked_path(self.root,'evaluation/batches/sealed_manifest.json'))
        expected=dict(schema_version='1.0',plan_commit=PLAN_COMMIT,plan_sha256=digest(plan_raw),dataset_sha256=pilot.manifest['dataset_manifest_sha256'],ground_truth_sha256=pilot.truth_hash,cases={cid:c['meta'] for cid,c in self.all_cases.items()})
        require(seal==expected,'Sealed batch manifest drift')
        self.seal_hash=digest(canonical(seal))
        result_schema=checked_path(self.root,self.schema_path).read_bytes()
        dry_schema=checked_path(self.root,'evaluation/batches/dry_run_summary.schema.json').read_bytes()
        self.campaign_hash=digest(canonical(dict(seal=seal,result_schema=digest(result_schema),dry_schema=digest(dry_schema))))
        self.manifest=copy.deepcopy(pilot.manifest)
        self.manifest.update(batch_id=batch_id,campaign_id=CAMPAIGN_ID,campaign_manifest_sha256=self.campaign_hash,cases=[self.all_cases[c]['meta'] for c in self.case_ids],result_schema_path=self.schema_path,result_schema_sha256=digest(result_schema))
        self.manifest_hash=digest(canonical(self.manifest));self.cases={cid:self.all_cases[cid] for cid in self.case_ids}
        self.dataset=pilot.dataset;self.truth_hash=pilot.truth_hash
        self.instructions=pilot.instructions;self.output_schema=pilot.output_schema
        a,b=self.case_ids
        self.order=[(a,'OpenAI'),(b,'OpenAI'),(b,'Anthropic'),(a,'Anthropic'),(a,'Gemini'),(b,'Gemini'),(a,'Semgrep'),(b,'Semgrep')]
    def revalidate(self):
        fresh=BatchInputs(self.batch_id,self.root)
        require(fresh.manifest_hash==self.manifest_hash and fresh.campaign_hash==self.campaign_hash,'Batch source/configuration drift')
        return fresh
    def revisions(self):
        return {cid:{k:self.cases[cid]['meta'][k] for k in ['pr_number','head_sha','base_sha','merge_base_sha','head_source_sha256','baseline_source_sha256','canonical_diff_sha256','provider_payload_sha256','static_input_sha256']} for cid in self.case_ids}


class BatchAuthorization(Authorization):
    def __init__(self,data,frozen,clock=None):
        require(isinstance(data,dict) and data.get('schema_version')=='2.0' and data.get('acknowledgment')==BATCH_ACK,'Selected-batch authorization required')
        extras={'schema_version','batch_id','campaign_id','campaign_manifest_hash','research_plan_commit','revision_bindings'}
        require(extras<=data.keys())
        require(data['batch_id']==frozen.batch_id and data['campaign_id']==CAMPAIGN_ID and data['campaign_manifest_hash']==frozen.campaign_hash and data['research_plan_commit']==PLAN_COMMIT and data['revision_bindings']==frozen.revisions(),'Batch authorization scope mismatch')
        require('batch_manifest_hash' in data and 'pilot_manifest_hash' not in data)
        converted={k:v for k,v in data.items() if k not in extras and k!='batch_manifest_hash'}
        converted.update(acknowledgment=core.ACK,pilot_manifest_hash=data['batch_manifest_hash'])
        super().__init__(converted,frozen,clock)
        require(self.maximum<=money(frozen.batch['proposed_reservation_ceiling_usd'])<=money('0.10'),'Batch reservation ceiling exceeds proposal')
        from .adapters import sdk_versions
        require(data['sdk_versions']==sdk_versions(),'SDK versions not approved')
        require(set(data['returned_models'])==set(core.PROVIDERS),'Unexpected returned-model provider')
        self.data=copy.deepcopy(data);self.hash=digest(canonical(self.data));self.frozen=frozen

    def validate_dispatch(self):
        fresh=BatchAuthorization(self.data,self.frozen)
        require(fresh.hash==self.hash,'Authorization changed after validation')


def authorization_template(frozen):
    from .adapters import sdk_versions
    return dict(schema_version='2.0',acknowledgment='',approval_id=None,dataset_commit=FROZEN,batch_manifest_hash=frozen.manifest_hash,harness_hash=core.harness_hash(),expires_at_utc=None,case_ids=list(frozen.case_ids),analyzers=list(core.ANALYZERS),limits=frozen.manifest['limits'],max_requests=dict(OpenAI=2,Anthropic=2,Gemini=2,Semgrep=2),models=frozen.manifest['proposed_models'],returned_models={p:[] for p in core.PROVIDERS},sdk_versions=sdk_versions(),model_access_confirmed=False,billing_bound_confirmed=False,max_spend_usd=None,pricing={},batch_id=frozen.batch_id,campaign_id=CAMPAIGN_ID,campaign_manifest_hash=frozen.campaign_hash,research_plan_commit=PLAN_COMMIT,revision_bindings=frozen.revisions())
