"""Sealed plan, expiring approval, private append-only journal; no SDK/network imports.
Patterns adapted from evaluation/pilot/harness/core.py and campaign.py without
importing their execution paths or touching their data, budgets or recovery events.
"""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
import fcntl
import hashlib
import json
import os
import re
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = 'demo-review-campaign-v1'
PRODUCTION_PLAN = ROOT.parent/'ai-pr-review-test-cases/.demo-private/demo-review-campaign-v1/plan.json'
PAIRS = {16:('openai','claude'),17:('gemini','openai'),18:('claude','gemini'),19:('openai','gemini'),20:('claude','openai'),21:('gemini','claude'),22:('openai','gemini'),23:('claude','gemini')}
BACKEND_FILES = ['review_common.py','review_schemas.py','schemas.py','openai_review_service.py','claude_review_service.py','gemini_review_service.py','model_catalog.py','model_catalog_policy.py','model_selection_schemas.py','selected_review_adapter.py','review_persistence_service.py','review_repository.py','database.py','models.py']

from .diagnostics import SafetyError

def require(value, message='Safety check failed', *, code='SAFETY_CHECK_FAILED', stage=None):
    if not value:
        error=SafetyError(message, code=code)
        if stage is not None:error.failure_stage=stage
        raise error

def canonical(value): return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
def digest(value): return hashlib.sha256(value).hexdigest()
def now(): return datetime.now(timezone.utc)
def stamp(): return now().isoformat()
def sha(value): return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{64}',value) is not None

def money(value):
    require(type(value) is str and re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]{1,9})?',value), 'Invalid monetary value')
    return Decimal(value)

def timestamp(value):
    try:
        result=datetime.fromisoformat(value);require(result.tzinfo is not None)
        return result.astimezone(timezone.utc)
    except (ValueError,TypeError): raise SafetyError('Invalid timestamp') from None

def private(path, directory=False):
    require(not path.is_symlink(),'Symlinks prohibited')
    s=path.stat();require(s.st_uid==os.getuid() and s.st_mode & 0o077==0,'Unsafe local permissions/owner')
    require(path.is_dir() if directory else path.is_file(),'Unexpected file type')

def read_json(path):
    private(path)
    def pairs(items):
        result={}
        for k,v in items: require(k not in result,'Duplicate JSON key');result[k]=v
        return result
    require(path.stat().st_size<=2_000_000,'Oversized local artifact')
    try:return json.loads(path.read_text(),object_pairs_hook=pairs,parse_constant=lambda _:require(False,'Nonfinite JSON'))
    except (ValueError,UnicodeError):raise SafetyError('Invalid JSON') from None

def fsync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def publish(path,value):
    """Atomic create-only publication, fsynced on disk. Never replace evidence."""
    private(path.parent,True)
    tmp=path.parent/('.pending-'+uuid.uuid4().hex)
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(canonical(value)+b'\n');stream.flush();os.fsync(stream.fileno())
    os.link(tmp,path,follow_symlinks=False)  # EEXIST rather than overwrite.
    fsync_dir(path.parent);tmp.unlink();fsync_dir(path.parent)

def fingerprint():
    paths=list((ROOT/'demo_guard').glob('*.py'))+[ROOT/'backend'/n for n in BACKEND_FILES]
    return digest(canonical({str(p.relative_to(ROOT)):digest(p.read_bytes()) for p in sorted(paths)}))

def versions():return {p:version(p) for p in ('openai','anthropic','google-genai')}

class Plan:
    def __init__(self,path):
        self.path=Path(path).absolute();require(not self.path.is_symlink())
        self.path=self.path.resolve();self.directory=self.path.parent;private(self.directory,True)
        self.data=read_json(self.path);self.hash=digest(self.path.read_bytes());self.semantic_hash=digest(canonical(self.data))
        seal=self.path.with_suffix('.sha256');private(seal)
        require(seal.read_text().split()==[self.hash,self.path.name],'Plan seal mismatch')
        from .campaigns import spec_for,validate_second
        self.spec=spec_for(self.path)
        self.campaign_id=self.data['campaign_id'];self.result_policy='strict-v1'
        self.maximum=self.spec.maximum if self.spec else 16
        self.ceiling=self.spec.ceiling if self.spec else '0.30'
        self.holds=self.spec.holds if self.spec else '0.262'
        if self.spec:
            require(self.hash==self.spec.plan_sha256,code='CAMPAIGN_REGISTRY')
            require(self.maximum==self.data['limits']['max_requests'] and self.ceiling==self.data['limits']['campaign_ceiling_usd'],code='CAMPAIGN_REGISTRY')
            require(money(self.holds)==sum(money(v['per_request_reservation_ceiling_usd']) for v in self.data['requests']),code='CAMPAIGN_REGISTRY')
        if self.spec and self.spec.predecessors:
            if self.campaign_id == 'demo-review-campaign-v3':
                from .campaigns import validate_third
                validate_third(self)
            else:validate_second(self)
            return
        d=self.data;require(d['campaign_id']==CAMPAIGN and d['schema_version']=='1.0')
        require(d['status']=='prepared_not_executable' and d['execution_authorized'] is False)
        self.limits=d['limits'];require(self.limits==dict(max_requests=16,requests_by_provider={'openai':5,'claude':5,'gemini':6},max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0,fallbacks=0,continuations=0,concurrency=1,cooldown_seconds=15,campaign_ceiling_usd='0.30'),'Plan limits drift')
        self.slots=d['requests'];self.cases={c['pr_number']:c for c in d['cases']}
        require(len(self.slots)==16 and len(self.cases)==8 and set(self.cases)==set(PAIRS))
        expected=[(n,p) for n,ps in PAIRS.items() for p in ps]
        require([(r['pr_number'],r['provider']) for r in self.slots]==expected,'Assignments changed')
        for i,r in enumerate(self.slots,1):
            require(r['request_id']==f'DEMO-REVIEW-{i:02}' and r['url']==f"https://github.com/krenares/ai-pr-review-test-cases/pull/{r['pr_number']}")
            require(r['returned_model_allowlist']==[r['model']] and re.fullmatch(r'[A-Za-z0-9._:-]{1,100}',r['model']))
            require(r['conservative_input_token_reservation_basis']==10000 and r['max_output_tokens_including_thinking']==3000)
            require(r['full_eligible_file_coverage'] is True and type(r['diff_characters']) is int and 0<r['diff_characters']<=3000)
            c=self.cases[r['pr_number']]
            require(c['merge_base_sha']==c['base_sha'] and c['changed_files']==1 and c['draft'] is True and c['state']=='open')
            for k in ['base_sha','head_sha']:require(re.fullmatch(r'[0-9a-f]{40}',r[k]) and r[k]==c[k])
            for k in ['payload_sha256','patch_sha256']:require(sha(r[k]) and r[k]==c[k])
            for k in ['baseline_sha256','head_sha256','canonical_diff_sha256']:require(sha(c[k]))
            require(r['model'] in d['pricing']['models'],'Model not in sealed pricing')
            price=d['pricing']['models'][r['model']];require(price['provider']==r['provider'])
            require(r['per_request_reservation_ceiling_usd']==price['reservation_usd'])
            bound=(Decimal(10000)*money(price['input_rate'])*money(price['reservation_input_cost_multiplier'])+Decimal(3000)*money(price['output_rate']))/Decimal(1000000)
            require(0<bound<=money(r['per_request_reservation_ceiling_usd']))
        require(sum(money(r['per_request_reservation_ceiling_usd']) for r in self.slots)==money('0.262')<=money('0.30'),'Reservation accounting changed')
    def unchanged(self):require(digest(self.path.read_bytes())==self.hash and digest(canonical(self.data))==self.semantic_hash,'Plan changed during execution')

class Approval:
    def __init__(self,path,plan):
        self.path=Path(path);self.data=read_json(self.path);self.hash=digest(self.path.read_bytes());self.semantic_hash=digest(canonical(self.data));self.plan=plan;self.validate()
    def validate(self):
        a=self.data;p=self.plan;p.unchanged();require(digest(self.path.read_bytes())==self.hash and digest(canonical(self.data))==self.semantic_hash,'Approval modified',code='AUTHORIZATION_CHANGED')
        require(a['scope']=='execute_demo_campaign' and a['approved'] is True and a['operator_confirmed'] is True and a['budget_not_invoice_cap_ack'] is True,code='AUTHORIZATION_FAILED')
        require(a['plan_path']==str(p.path) and a['ledger_directory']==str(p.directory/'execution'),'Approval storage binding mismatch',code='AUTHORIZATION_BINDING')
        require(a['campaign_id']==p.campaign_id and a['plan_sha256']==p.hash and a['guard_sha256']==fingerprint(),'Authorization binding mismatch',code='AUTHORIZATION_BINDING')
        require(a['maximum_usd']==p.ceiling and a['max_requests']==p.maximum,code='AUTHORIZATION_LIMITS')
        require(a['sdk_versions']==versions()==p.data['sdk_versions'],code='AUTHORIZATION_SDK')
        require(a['pricing_sha256']==digest(canonical(p.data['pricing']['models'])),code='AUTHORIZATION_PRICING')
        if p.spec and p.spec.predecessors:
            from .campaigns import Coordinator
            require(self.path.resolve().parent==p.directory/'authorizations',code='AUTHORIZATION_BINDING')
            private(p.directory/'authorizations',True)
            require(a['exclusive_operator_confirmed'] is True and a['application_isolation']=='normal_services_stopped',code='OPERATOR_ISOLATION')
            require(timedelta(0)<=now()-timestamp(a['exclusive_operator_checked_at'])<=timedelta(hours=4),code='OPERATOR_ISOLATION')
            require(a['ordered_requests_sha256']==digest(canonical(p.slots)) and a['previous_campaigns_sha256']==Coordinator(p).snapshot(),code='AUTHORIZATION_BINDING')
        created=timestamp(a['created_at']);expires=timestamp(a['expires_at']);checked=timestamp(a['pricing_checked_at'])
        require(created<=now()<expires and expires-created<=timedelta(hours=4),'Expired/invalid approval',code='AUTHORIZATION_EXPIRED')
        require(timedelta(0)<=now()-checked<=timedelta(hours=24),'Stale pricing attestation',code='AUTHORIZATION_PRICING')

class Journal:
    def __init__(self,plan):
        self.plan=plan;self.home=plan.directory/'execution';self.claim=plan.directory/'execution-claim.json';self.events=[];self.read_only_history=False
    def writable(self):
        require(not self.read_only_history and (not self.plan.spec or self.plan.spec.executable),code='CAMPAIGN_READ_ONLY')
    @contextmanager
    def locked(self):
        private(self.plan.directory,True)
        fd=os.open(self.plan.directory/'execution.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            require(os.fstat(fd).st_mode & 0o077==0 and os.fstat(fd).st_uid==os.getuid())
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SafetyError('Campaign lock held') from None
            yield self
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def begin(self,approval):
        self.writable()
        require(not self.claim.exists() and not self.home.exists(),'Campaign already claimed; no replay/resume')
        self.binding={'plan':self.plan.hash,'guard':fingerprint(),'approval':approval.hash}
        publish(self.claim,self.binding)  # Crash here permanently blocks replay.
        self.home.mkdir(mode=0o700);fsync_dir(self.plan.directory)
        (self.home/'receipts').mkdir(mode=0o700);fsync_dir(self.home)
        self.append('start',None,self.binding)
    def load(self):
        if self.plan.spec and not self.plan.spec.executable:
            self.read_only_history=True
            return self.check()
        self.binding=read_json(self.claim);require(self.binding['plan']==self.plan.hash and self.binding['guard']==fingerprint(),'Executable/plan drift')
        private(self.home,True);private(self.home/'receipts',True)
        require(all(p.name=='receipts' or re.fullmatch(r'\d{6}\.json',p.name) for p in self.home.iterdir()),'Interrupted/unexpected event file')
        require(len(list(self.home.glob('*.json')))<=6*self.plan.maximum+2,'Unexpected journal size')
        self.events=[];previous='0'*64
        for i,path in enumerate(sorted(self.home.glob('*.json')),1):
            event=read_json(path);require(set(event)=={'seq','previous','kind','slot','at','data','hash'});timestamp(event['at']);require(path.name==f'{i:06}.json' and event['seq']==i and event['previous']==previous)
            require(event['hash']==digest(canonical({k:v for k,v in event.items() if k!='hash'})),'Journal hash mismatch')
            previous=event['hash'];self.events.append(event)
        return self.check()
    def check(self):
        if self.read_only_history:
            from .campaigns import history
            state=history(self.plan.spec)
            return {k:state[k] for k in ['stages','consumed_slots','unresolved_slots','held_usd','outgoing','halted','completed']}
        reserved={};stages={};halted=False;finished=False;outgoing=0;observed={};analyses={}
        require(self.events and self.events[0]['kind']=='start' and self.events[0]['data']==self.binding)
        for event in self.events[1:]:
            kind,key,data=event['kind'],event['slot'],event['data']
            require(not halted and not finished,'Events after terminal state')
            if kind=='reserve':
                require(len(reserved)<self.plan.maximum and all(v=='completed' for v in stages.values()),'Concurrent/duplicate request')
                slot=self.plan.slots[len(reserved)];require(key==slot['request_id'] and data=={'request_hash':digest(canonical(slot)),'hold_usd':slot['per_request_reservation_ceiling_usd']})
                require(key not in reserved);reserved[key]=money(data['hold_usd']);stages[key]='reserved'
            elif kind=='halt':halted=True
            elif kind=='finish':require(len(stages)==self.plan.maximum and all(v=='completed' for v in stages.values()));finished=True
            else:
                require(key in stages,'Unknown slot')
                transitions={'dispatch':('reserved','dispatching'),'outgoing':('dispatching','outgoing'),'observed':('outgoing','observed'),'provider_result':('observed','validated'),'completed':('validated','completed')}
                require(kind in transitions and stages[key]==transitions[kind][0],'Invalid event transition')
                if kind=='outgoing':
                    require(sha(data['body_sha256']) and sha(data['payload_sha256']) and type(data['wire_bytes']) is int and 0<data['wire_bytes']<=10000)
                    require(data['payload_sha256']==self.plan.slots[len(reserved)-1]['payload_sha256'] and data['wire_bytes']<=10000)
                    outgoing+=1
                if kind=='observed':
                    require(set(data)=={'http_status','model','usage'} and type(data['http_status']) is int)
                    observed[key]=data
                if kind=='provider_result':
                    from .runner import result_valid
                    slot=next(s for s in self.plan.slots if s['request_id']==key)
                    result_valid(self.plan,slot,data,observed[key]);analyses[key]=data
                if kind=='completed':
                    from .runner import result_valid
                    slot=next(s for s in self.plan.slots if s['request_id']==key)
                    require(set(data)=={'review_id','conservative_usage_cost_usd','usage'})
                    require(str(uuid.UUID(data['review_id']))==data['review_id'])
                    require(data['usage']==observed[key]['usage'] and data['conservative_usage_cost_usd']==result_valid(self.plan,slot,analyses[key],observed[key]))
                stages[key]=transitions[kind][1]
            require(sum(reserved.values())<=money(self.plan.ceiling) and outgoing<=self.plan.maximum)
        receipts={p.stem:read_json(p) for p in (self.home/'receipts').iterdir()}
        require(set(receipts)==set(reserved),'Reservation receipt/journal mismatch')
        for k,value in receipts.items():
            require(value==next(e['data'] for e in self.events if e['kind']=='reserve' and e['slot']==k),'Consumed receipt tampered')
        return {'stages':stages,'consumed_slots':len(stages),'unresolved_slots':[k for k,v in stages.items() if v!='completed'],'held_usd':str(sum(reserved.values())),'outgoing':outgoing,'halted':halted,'completed':finished}
    def append(self,kind,key,data):
        self.writable()
        self.plan.unchanged()
        require(read_json(self.claim)==self.binding,'Claim changed')
        require(all(read_json(self.home/f"{e['seq']:06}.json")==e for e in self.events),'Existing journal changed')
        require(set(p.name for p in self.home.iterdir())=={'receipts',*(f"{e['seq']:06}.json" for e in self.events)},'Unexpected partial journal file')
        event={'seq':len(self.events)+1,'previous':self.events[-1]['hash'] if self.events else '0'*64,'kind':kind,'slot':key,'at':stamp(),'data':data}
        event['hash']=digest(canonical(event))
        self.events.append(event)
        try:self.check()
        finally:self.events.pop()
        publish(self.home/f"{event['seq']:06}.json",event);self.events.append(event)
        self.check()
    def reserve(self,slot):
        self.writable()
        self.check()
        data={'request_hash':digest(canonical(slot)),'hold_usd':slot['per_request_reservation_ceiling_usd']}
        # Validate before publishing an immutable second consumption receipt.
        state=self.check();require(len(state['stages'])<self.plan.maximum and self.plan.slots[len(state['stages'])]==slot)
        require(not state['halted'] and not state['completed'] and all(v=='completed' for v in state['stages'].values()))
        publish(self.home/'receipts'/(slot['request_id']+'.json'),data)
        self.append('reserve',slot['request_id'],data)
