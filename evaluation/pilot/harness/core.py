"""Frozen input verification, explicit authorization and durable at-most-once ledger."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
FROZEN = '8cbf94135099cf8c8e10115bc425068405936ffd'
CASES = ('PY-02', 'TS-03')
PROVIDERS = ('OpenAI', 'Anthropic', 'Gemini')
ANALYZERS = (*PROVIDERS, 'Semgrep')
ACK = 'I explicitly authorize this bounded live pilot; project-owner approval is not independent expert validation.'
ORDER = [('PY-02','OpenAI'),('TS-03','OpenAI'),('TS-03','Anthropic'),('PY-02','Anthropic'),('PY-02','Gemini'),('TS-03','Gemini'),('PY-02','Semgrep'),('TS-03','Semgrep')]

class SafetyError(Exception):
    """Only constant, credential-free messages may be supplied."""


def require(condition, message='Safety validation failed'):
    if not condition: raise SafetyError(message)


def digest(raw): return hashlib.sha256(raw).hexdigest()
def canonical(value): return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def utc(): return datetime.now(timezone.utc).isoformat()

def read_json(path):
    require(not path.is_symlink(), 'Symlink refused')
    def unique(pairs):
        out={}
        for key,value in pairs:
            require(key not in out,'Duplicate JSON keys refused');out[key]=value
        return out
    try: return json.loads(path.read_bytes(),object_pairs_hook=unique)
    except (ValueError,OSError): raise SafetyError('Invalid local JSON') from None


def checked_path(root, relative):
    require(isinstance(relative,str) and not Path(relative).is_absolute())
    p = root / relative
    require('..' not in Path(relative).parts and p.resolve().is_relative_to(root.resolve()),'Unsafe artifact path')
    require(not any(x.is_symlink() for x in [p,*p.parents] if x != root.parent),'Symlink refused')
    return p


def git_bytes(root,path):
    out=subprocess.run(['git','-C',str(root),'show',FROZEN+':'+path],capture_output=True)
    require(out.returncode==0,'Frozen commit artifact unavailable')
    return out.stdout


class FrozenInputs:
    def __init__(self, root=ROOT):
        self.root=Path(root); self.manifest=self.load('evaluation/pilot/pilot_manifest.json')
        self.manifest_hash=digest(canonical(self.manifest))
        self.dataset=self.load('evaluation/cases.json')
        # Ground truth is hashed for provenance, never passed to an analyzer.
        self.truth_hash=digest(self.bytes('evaluation/ground_truth.json'))
        m=self.manifest
        require(digest(self.bytes('evaluation/cases.json'))==m['dataset_manifest_sha256'])
        require(self.truth_hash==m['ground_truth_sha256'])
        require(tuple(x['case_id'] for x in m['cases'])==CASES)
        require(m['limits']==dict(max_files=1,max_diff_characters=3000,provider_timeout_seconds=30,output_generation_tokens_per_provider=3000,provider_concurrency=1,cooldown_seconds=15))
        require((m['maximum_paid_provider_requests'],m['maximum_static_jobs'],m['maximum_semgrep_scan_subprocesses'],m['automatic_retries'])==(6,2,4,0))
        self.instructions=self.bytes(m['instruction_path']).decode()
        require(digest(self.instructions.encode())==m['instruction_sha256'])
        self.output_schema=self.load(m['output_schema_path'])
        require(digest(self.bytes(m['output_schema_path']))==m['output_schema_sha256'])
        require(digest(self.bytes('evaluation/pilot/run_result.schema.json'))==m['result_schema_sha256'])
        require(digest(self.bytes(m['semgrep']['rule_file']))==m['semgrep']['rule_file_sha256'])
        # Pin the production service/preparer implementations without modifying them.
        for name in ['review_common.py','review_schemas.py','schemas.py','github_service.py','openai_review_service.py','claude_review_service.py','gemini_review_service.py','static_service.py','static_source.py','static_schemas.py','static_analyzer.py']:
            self.bytes('backend/'+name)
        self.cases={}
        for c in m['cases']:
            cid=c['case_id']; d=next(x for x in self.dataset['cases'] if x['case_id']==cid); pub=d['publication']
            require(c['pr_url']==d['pr_url'] and c['pr_number']==pub['pr_number'])
            require(c['head_sha']==pub['head_commit_sha'] and c['base_sha']==c['merge_base_sha']==pub['base_commit_sha'])
            for prefix in ['snapshot','provider_payload','static_input']:
                require(digest(self.bytes(c[prefix+'_path']))==c[prefix+'_sha256'])
            snapshot=self.load(c['snapshot_path']); payload=self.bytes(c['provider_payload_path']); static=self.load(c['static_input_path'])
            require(snapshot['head_sha']==c['head_sha'] and snapshot['base_sha']==c['base_sha'] and snapshot['merge_base_sha']==c['merge_base_sha'])
            pr=snapshot['normalized_pr']
            require(pr['number']==c['pr_number'] and pr['repository']=='krenares/ai-pr-review-test-cases')
            require(pr['changed_files']==1 and not pr['incomplete'] and not pr['warnings'] and pr['files_omitted']==0 and len(pr['files'])==1)
            file=pr['files'][0]
            require(file['filename']==c['source_files'][0] and file['patch_status']=='available')
            require(digest(file['patch'].encode())==c['github_patch_sha256'] and len(file['patch'])<=3000)
            require(json.loads(payload)==dict(repository=pr['repository'],number=pr['number'],files=[dict(file_path=file['filename'],patch=file['patch'])]))
            require(static['head_sha']==c['head_sha'] and static['baseline_sha']==c['merge_base_sha'])
            for side,key in [('head','head_files'),('baseline','baseline_files')]:
                require(list(static[key])==c['source_files'])
                raw=self.bytes(c[side+'_fixture_path'])
                require(static[key][file['filename']].encode()==raw and digest(raw)==c[side+'_source_sha256'])
                require(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==c[side+'_blob_sha'])
            self.cases[cid]=dict(meta=c,pr=pr,payload=payload,static=static)
    def revalidate(self):
        fresh=FrozenInputs(self.root)
        require(fresh.manifest_hash==self.manifest_hash,'Frozen input drift')
        return fresh

    def bytes(self,path):
        p=checked_path(self.root,path)
        raw=p.read_bytes()
        require(raw==git_bytes(self.root,path),'Frozen artifact drift')
        return raw
    def load(self,path):
        try:return json.loads(self.bytes(path))
        except (ValueError,KeyError):raise SafetyError('Invalid frozen JSON') from None


def harness_hash():
    base=Path(__file__).resolve().parent.parent
    paths=sorted([*base.joinpath('harness').glob('*.py'),base/'run.py'])
    return digest(canonical({str(p.relative_to(base)):digest(p.read_bytes()) for p in paths}))


def money(value):
    try:
        require(isinstance(value,str)); d=Decimal(value)
        require(d.is_finite() and d>=0)
        return d
    except (InvalidOperation,TypeError):raise SafetyError('Invalid monetary limit') from None


class Authorization:
    def __init__(self, data, frozen, clock=None):
        required={'acknowledgment','approval_id','dataset_commit','pilot_manifest_hash','harness_hash','expires_at_utc','case_ids','analyzers','limits','max_requests','models','returned_models','sdk_versions','model_access_confirmed','billing_bound_confirmed','max_spend_usd','pricing'}
        require(isinstance(data,dict) and set(data)==required,'Unknown/incomplete approval fields')
        import copy
        data=copy.deepcopy(data)
        self.data=data;self.hash=digest(canonical(data));clock=clock or datetime.now(timezone.utc)
        require(data.get('acknowledgment')==ACK,'Separate explicit approval artifact required')
        require(isinstance(data.get('approval_id'),str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}',data['approval_id']))
        require(data.get('dataset_commit')==FROZEN and data.get('pilot_manifest_hash')==frozen.manifest_hash)
        require(data.get('harness_hash')==harness_hash(),'Harness configuration changed')
        try: expires=datetime.fromisoformat(data['expires_at_utc'])
        except (ValueError,KeyError):raise SafetyError('Invalid approval expiry') from None
        require(expires.tzinfo is not None and 0<(expires-clock).total_seconds()<=86400,'Approval expired or overlong')
        require(data.get('case_ids')==list(getattr(frozen,'case_ids',CASES)) and data.get('analyzers')==list(ANALYZERS))
        require(canonical(data.get('limits'))==canonical(frozen.manifest['limits']))
        require(data.get('max_requests')==dict(OpenAI=2,Anthropic=2,Gemini=2,Semgrep=2))
        require(data.get('models')==frozen.manifest['proposed_models'],'Unapproved model selection')
        require(data.get('model_access_confirmed') is True and data.get('billing_bound_confirmed') is True,'Model/billing confirmation missing')
        self.expires=expires
        require(isinstance(data.get('returned_models'),dict) and all(isinstance(data['returned_models'].get(p),list) and 1<=len(data['returned_models'][p])<=3 and all(isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,100}',v) for v in data['returned_models'][p]) for p in PROVIDERS),'Returned model allowlist missing')
        self.holds={};self.rates={};self.maximum=money(data.get('max_spend_usd'))
        require(self.maximum>0)
        domains={'OpenAI':('openai.com',),'Anthropic':('anthropic.com','claude.com'),'Gemini':('google.com','ai.google.dev')}
        from urllib.parse import urlsplit
        for provider in PROVIDERS:
            try: price=data['pricing'][provider];u=urlsplit(price['source']);day=datetime.fromisoformat(price['verified_at_utc'])
            except (KeyError,ValueError):raise SafetyError('Pricing unavailable') from None
            require(not u.username and not u.password and not u.query,'Unsafe pricing URL')
            require(u.scheme=='https' and u.hostname and any(u.hostname==domain or u.hostname.endswith('.'+domain) for domain in domains[provider]))
            require(day.tzinfo is not None and 0<=(clock-day).total_seconds()<=86400 and price.get('verified') is True)
            require(price.get('model')==data['models'][provider] and price.get('maximum_input_tokens')==20000)
            # Rates must conservatively include any applicable reasoning/cache-write tiers.
            i,o=money(price.get('maximum_input_usd_per_million')),money(price.get('maximum_output_usd_per_million'))
            require(i>0 and o>0,'Pricing rates uncertain')
            self.rates[provider]=(i,o);self.holds[provider]=(i*20000+o*3000)/Decimal(1000000)
        require(sum(self.holds.values())*2<=self.maximum,'Approved spending ceiling insufficient')


def atomic(path,value):
    require(not path.is_symlink(),'Symlink refused')
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.atomic-')
    try:
        os.fchmod(fd,0o600)
        with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        d=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


class Ledger:
    def __init__(self, directory, auth, frozen):
        self.directory=Path(directory);self.auth=auth;self.frozen=frozen
        results_root=frozen.root/'evaluation/.runs'
        require(self.directory.resolve().is_relative_to(results_root.resolve()),'Results must stay in ignored evaluation storage')
        ignored=subprocess.run(['git','-C',str(frozen.root),'check-ignore','--quiet','--no-index',str(self.directory/'probe')],capture_output=True)
        tracked=subprocess.run(['git','-C',str(frozen.root),'ls-files','--',str(self.directory)],capture_output=True)
        require(ignored.returncode==0 and tracked.returncode==0 and not tracked.stdout,'Results storage must be Git-ignored and untracked')
        require(not any(p.is_symlink() for p in [self.directory,*self.directory.parents] if p!=frozen.root.parent))
        results_root.mkdir(exist_ok=True,mode=0o700);os.chmod(results_root,0o700)
        self.directory.mkdir(parents=True,exist_ok=True,mode=0o700);os.chmod(self.directory,0o700)
        self.path=self.directory/'ledger.json'
    @contextmanager
    def locked(self):
        fd=os.open(self.directory/'execution.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SafetyError('Another pilot process holds the lock') from None
            if self.path.exists():
                self.state=read_json(self.path)
                require(self.state.get('authorization_hash')==self.auth.hash and self.state.get('manifest_hash')==self.frozen.manifest_hash,'Authorization/manifest mismatch')
                require(isinstance(self.state.get('jobs'),dict) and type(self.state.get('github_gets')) is int)
                require(not self.state.get('halted') and all(j.get('status')=='completed' for j in self.state['jobs'].values()),'Unfinished/failed reservation requires manual investigation; no replay')
                require(set(self.state)=={'authorization_hash','manifest_hash','jobs','github_gets','halted','last_dispatch_at'})
            else:
                require(not any(p.name!='execution.lock' for p in self.directory.iterdir()),'Ledger missing from existing run directory')
                self.state=dict(authorization_hash=self.auth.hash,manifest_hash=self.frozen.manifest_hash,jobs={},github_gets=0,halted=False,last_dispatch_at=None)
            self.check();yield self
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def begin_run(self):
        require(not self.state['jobs'],'Existing experiment reservations cannot be replayed')
    def complete_run(self):pass
    def current_jobs(self):return self.state['jobs']
    def current_github_gets(self):return self.state['github_gets']
    def save(self):atomic(self.path,self.state)
    def check(self):
        require(0<=self.state['github_gets']<=4)
        totals={p:0 for p in ANALYZERS};held=Decimal(0);scans=0
        for key,j in self.state['jobs'].items():
            require(j.get('case_id') in getattr(self.frozen,'case_ids',CASES) and j.get('analyzer') in ANALYZERS and key==j['case_id']+'--'+j['analyzer'])
            require(j.get('status') in ['reserved','dispatching','completed','failed','unknown_outcome'])
            if j['status']=='completed':require(j['provider_attempts']==1 and j['scan_attempts']==0 if j['analyzer'] in PROVIDERS else j['scan_attempts']==2 and j['provider_attempts']==0,'Completed state counters uncertain')
            require(type(j.get('provider_attempts')) is int and j['provider_attempts'] in [0,1])
            require(type(j.get('scan_attempts')) is int and 0<=j['scan_attempts']<=2)
            totals[j['analyzer']]+=1;scans+=j['scan_attempts'];held+=money(j['held_usd'])
            require(money(j['held_usd'])==(self.auth.holds[j['analyzer']] if j['analyzer'] in PROVIDERS else 0))
        require(all(totals[p]<=2 for p in totals) and sum(totals[p] for p in PROVIDERS)<=6 and scans<=4 and held<=self.auth.maximum,'Durable request/spend budget exhausted')
    def reserve(self,cid,provider):
        require(cid in getattr(self.frozen,'case_ids',CASES) and provider in ANALYZERS and not self.state['halted'])
        key=cid+'--'+provider;require(key not in self.state['jobs'],'Duplicate reservation refused')
        self.state['jobs'][key]=dict(case_id=cid,analyzer=provider,status='reserved',provider_attempts=0,scan_attempts=0,held_usd=str(self.auth.holds.get(provider,Decimal(0))),reserved_at=utc())
        self.check();self.save();return key
    def dispatch(self,key,scanner=False):
        j=self.state['jobs'][key]
        require(j['status'] in ['reserved','dispatching'])
        if scanner:
            require(j['analyzer']=='Semgrep' and j['scan_attempts']<2);j['scan_attempts']+=1
        else:
            require(j['analyzer'] in PROVIDERS and j['provider_attempts']==0)
            j['provider_attempts']=1
        j['status']='dispatching';self.state['last_dispatch_at']=utc();self.check();self.save()
    def github(self):
        require(self.state['github_gets']<4);self.state['github_gets']+=1;self.save()
    def finish(self,key,success):
        self.state['jobs'][key]['status']='completed' if success else 'failed'
        if not success:self.state['halted']=True
        self.check();self.save()
