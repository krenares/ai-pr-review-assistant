"""Trusted campaign registry and read-only consumed-identity checks. No discovery APIs.
New campaigns require code review: never infer execution authority from a directory.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import fcntl
import os
import re

PRIVATE_ROOT=Path(__file__).resolve().parents[2]/'ai-pr-review-test-cases/.demo-private'

@dataclass(frozen=True)
class CampaignSpec:
    campaign_id: str
    plan_path: Path
    plan_sha256: str
    maximum: int
    holds: str
    ceiling: str
    predecessors: tuple = ()
    executable: bool = False
    historical_guard: str | None = None

SPECS=(
    CampaignSpec('demo-review-campaign-v1',PRIVATE_ROOT/'demo-review-campaign-v1/plan.json',
        '87e04a12b04ee53192b4ca16ad0da554ce8b488493165a4f6bb264f85dc6f30b',16,'0.262','0.30',
        historical_guard='2b9af5b806aa10915e023cf2c4631c5b5015012152f7e618491819f50ed9e91d'),
    CampaignSpec('demo-review-campaign-v2',PRIVATE_ROOT/'demo-review-campaign-v2/plan.json',
        '3484c243075fcc66e86b8c2690efd90011e32bbfaf56aacad534526ff2987d60',13,'0.177','0.20',
        ('demo-review-campaign-v1',),False,
        historical_guard='ce0c4aa04ef24ef0578f5f3f49bfe721b4949849959db50e5d46c58ee760f57f'),
    CampaignSpec('demo-review-campaign-v3',PRIVATE_ROOT/'demo-review-campaign-v3/plan.json',
        'b9b913d27e79e56d4fd760bd77ee53b20f2a40c567c6d1a32ef66c13e00f007e',11,'0.169','0.20',
        ('demo-review-campaign-v1','demo-review-campaign-v2'),True),
)

def spec_for(path):
    path=Path(path).resolve()
    return next((s for s in SPECS if s.plan_path.resolve()==path),None)

def by_id(campaign_id):
    from .core import require
    found=[s for s in SPECS if s.campaign_id==campaign_id]
    require(len(found)==1,code='CAMPAIGN_REGISTRY')
    return found[0]

def identity(slot):
    """Account/campaign/run IDs do not provide an escape from content identity."""
    from .core import canonical,digest
    return digest(canonical(['krenares/ai-pr-review-test-cases',slot['pr_number'],
        slot['base_sha'],slot['head_sha'],slot['payload_sha256'],slot['provider'],slot['model']]))

def inventory(directory):
    from .core import private,digest,require
    private(directory,True)
    found={}
    for count,p in enumerate(directory.rglob('*'),1):
        require(count<=256,code='CAMPAIGN_HISTORY')
        require(not p.is_symlink(),code='CAMPAIGN_HISTORY')
        private(p,p.is_dir())
        if p.is_file():
            require(len(found)<128 and p.stat().st_size<=2_000_000,code='CAMPAIGN_HISTORY')
            found[str(p.relative_to(directory))]=digest(p.read_bytes())
    return found

def history(spec):
    """Read history against its original authorization, never authorize its replay.
Expiry is checked at historical start time, not reinterpreted at today's date.
No result is regenerated, normalized or reclassified by this reader.
"""
    from .core import Plan,read_json,require,private,canonical,digest,sha,timestamp,money
    plan=Plan(spec.plan_path);before_inventory=inventory(plan.directory);home=plan.directory/'execution';claim_path=plan.directory/'execution-claim.json'
    require(claim_path.exists() and home.exists(),code='CAMPAIGN_HISTORY')
    claim=read_json(claim_path)
    require(set(claim)=={'plan','guard','approval'} and claim['plan']==plan.hash and sha(claim['guard']) and sha(claim['approval']),code='CAMPAIGN_HISTORY')
    if spec.historical_guard:require(claim['guard']==spec.historical_guard,code='CAMPAIGN_HISTORY')
    auth_paths=list(plan.directory.glob('authorization-*.json'))
    if (plan.directory/'authorizations').exists():
        private(plan.directory/'authorizations',True);auth_paths+=list((plan.directory/'authorizations').glob('*.json'))
    require(len(auth_paths)<=20,code='CAMPAIGN_HISTORY')
    matching=[p for p in auth_paths if digest(p.read_bytes())==claim['approval']]
    require(len(matching)==1,code='CAMPAIGN_HISTORY');auth=read_json(matching[0])
    require(auth['approved'] is True and auth['operator_confirmed'] is True and auth['budget_not_invoice_cap_ack'] is True,code='CAMPAIGN_HISTORY')
    require(auth['scope']=='execute_demo_campaign' and auth['campaign_id']==spec.campaign_id and auth['plan_sha256']==plan.hash and auth['guard_sha256']==claim['guard'],code='CAMPAIGN_HISTORY')
    require(auth['plan_path']==str(plan.path) and auth['ledger_directory']==str(home) and auth['max_requests']==spec.maximum and auth['maximum_usd']==spec.ceiling,code='CAMPAIGN_HISTORY')
    private(home,True);private(home/'receipts',True)
    require(all(p.name=='receipts' or re.fullmatch(r'\d{6}\.json',p.name) for p in home.iterdir()),code='CAMPAIGN_HISTORY')
    paths=sorted(home.glob('*.json'));require(0<len(paths)<=6*spec.maximum+2,code='CAMPAIGN_HISTORY')
    previous='0'*64;events=[]
    for i,path in enumerate(paths,1):
        e=read_json(path);require(set(e)=={'seq','previous','kind','slot','at','data','hash'},code='CAMPAIGN_HISTORY')
        require(e['seq']==i and path.name==f'{i:06}.json' and e['previous']==previous and e['hash']==digest(canonical({k:v for k,v in e.items() if k!='hash'})),code='CAMPAIGN_HISTORY')
        timestamp(e['at']);previous=e['hash'];events.append(e)
    require(events[0]['kind']=='start' and events[0]['slot'] is None and events[0]['data']==claim,code='CAMPAIGN_HISTORY')
    from datetime import timedelta
    started=timestamp(events[0]['at']);created=timestamp(auth['created_at']);expires=timestamp(auth['expires_at'])
    require(created<=started<expires and expires-created<=timedelta(hours=4),code='CAMPAIGN_HISTORY')
    require(timedelta(0)<=started-timestamp(auth['pricing_checked_at'])<=timedelta(hours=24),code='CAMPAIGN_HISTORY')
    require(auth['sdk_versions']==plan.data['sdk_versions'] and auth['pricing_sha256']==digest(canonical(plan.data['pricing']['models'])),code='CAMPAIGN_HISTORY')
    if 'ordered_requests_sha256' in auth:require(auth['ordered_requests_sha256']==digest(canonical(plan.slots)),code='CAMPAIGN_HISTORY')
    stages={};reserved={};terminal=False;finished=False;outgoing=0
    transitions={'dispatch':('reserved','dispatching'),'outgoing':('dispatching','outgoing'),
        'observed':('outgoing','observed'),'provider_result':('observed','validated'),'completed':('validated','completed')}
    for e in events[1:]:
        kind,key,data=e['kind'],e['slot'],e['data'];require(not terminal,code='CAMPAIGN_HISTORY')
        if kind=='reserve':
            require(len(stages)<spec.maximum and all(v=='completed' for v in stages.values()),code='CAMPAIGN_HISTORY')
            slot=plan.slots[len(stages)]
            require(key==slot['request_id'] and key not in stages and data=={'request_hash':digest(canonical(slot)),'hold_usd':slot['per_request_reservation_ceiling_usd']},code='CAMPAIGN_HISTORY')
            stages[key]='reserved';reserved[key]=data
        elif kind in {'halt','finish'}:
            if kind=='finish':require(len(stages)==spec.maximum and all(v=='completed' for v in stages.values()),code='CAMPAIGN_HISTORY');finished=True
            terminal=True
        else:
            require(kind in transitions and key in stages and stages[key]==transitions[kind][0],code='CAMPAIGN_HISTORY')
            stages[key]=transitions[kind][1]
            if kind=='outgoing':outgoing+=1
    receipts={p.stem:read_json(p) for p in (home/'receipts').iterdir()}
    require(receipts==reserved,code='CAMPAIGN_HISTORY')
    held=sum(money(v['hold_usd']) for v in reserved.values());require(held<=money(spec.ceiling),code='CAMPAIGN_HISTORY')
    require(inventory(plan.directory)==before_inventory,code='CAMPAIGN_HISTORY')
    return dict(identities={identity(s) for s in plan.slots if s['request_id'] in stages},
        stages=stages,consumed_slots=len(stages),unresolved_slots=[k for k,v in stages.items() if v!='completed'],
        held_usd=str(held),outgoing=outgoing,halted=terminal and not finished,completed=finished,
        inventory_sha256=digest(canonical(before_inventory)),terminal_hash=previous,plan_sha256=plan.hash)

def validate_second(plan):
    from .core import Plan,require
    spec=plan.spec;source=Plan(by_id(spec.predecessors[0]).plan_path);d=plan.data
    require(d['campaign_id']==spec.campaign_id and d['schema_version']=='demo-campaign-planning-1.0' and d['kind']=='planning_only' and d['status']=='blocked_not_executable' and d['execution_authorized'] is False,code='CAMPAIGN_REGISTRY')
    require(d['requests']==source.slots[3:] and d['cases']==[c for c in source.data['cases'] if c['pr_number']!=16],code='CAMPAIGN_REGISTRY')
    expected={**source.limits,'max_requests':13,'requests_by_provider':{'openai':4,'claude':4,'gemini':5},'campaign_ceiling_usd':'0.20'}
    require(d['limits']==expected and d['pricing']['models']==source.data['pricing']['models'] and d['sdk_versions']==source.data['sdk_versions'],code='CAMPAIGN_REGISTRY')
    require(d['origin']['campaign_id']==source.campaign_id and d['origin']['plan_sha256']==source.hash and d['origin']['excluded_request_ids']==[s['request_id'] for s in source.slots[:3]],code='CAMPAIGN_REGISTRY')
    require(d['totals']['proposed_reservation_holds_usd']=='0.177' and d['totals']['proposed_campaign_ceiling_usd']=='0.20',code='CAMPAIGN_REGISTRY')
    plan.limits=d['limits'];plan.slots=d['requests'];plan.cases={c['pr_number']:c for c in d['cases']}
    require(len({identity(s) for s in plan.slots})==spec.maximum,code='CAMPAIGN_REGISTRY')

class Coordinator:
    def __init__(self,plan):self.plan=plan;self.spec=plan.spec
    @contextmanager
    def locked(self):
        from .core import require,private,SafetyError
        # Legacy synthetic fixtures never reach Runtime: real adapters require registration.
        if self.spec is None:yield;return
        require(self.spec.executable,code='CAMPAIGN_READ_ONLY')
        parent=self.plan.directory.parent;private(parent,True)
        fd=os.open(parent/'.demo-guard-campaigns.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            require(os.fstat(fd).st_uid==os.getuid() and os.fstat(fd).st_mode&0o077==0,code='CAMPAIGN_LOCKED')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SafetyError('Another demo campaign owns the lock',code='CAMPAIGN_LOCKED') from None
            yield
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def previous(self):
        from .core import require,canonical,digest,Plan
        if self.spec is None:return {},set()
        parent=self.plan.directory.parent
        require(all(not p.name.startswith('demo-review-campaign-') or (not p.is_symlink() and any(s.plan_path.parent.name==p.name and s.plan_path.parent.resolve()==p.resolve() for s in SPECS)) for p in parent.iterdir()),code='CAMPAIGN_REGISTRY')
        summaries={};consumed=set()
        for name in self.spec.predecessors:
            previous=by_id(name);state=history(previous)
            if self.plan.campaign_id == 'demo-review-campaign-v3':
                origin=self.plan.data['origins'][name]
                require(origin['plan_sha256']==state['plan_sha256'] and origin['historical_guard_sha256']==previous.historical_guard,code='CAMPAIGN_HISTORY')
                consumed_ids=[s['request_id'] for s in Plan(previous.plan_path).slots if s['request_id'] in state['stages']]
                require(origin['consumed_request_ids']==consumed_ids,code='CAMPAIGN_HISTORY')
                expected=(3,'0.085') if name=='demo-review-campaign-v1' else (2,'0.008')
                require((state['consumed_slots'],state['held_usd'])==expected,code='CAMPAIGN_HISTORY')
                require((origin['consumed_slots'],origin['held_usd'])==expected,code='CAMPAIGN_HISTORY')
            else:
                origin=self.plan.data['origin']
                require(origin['campaign_id']==name,code='CAMPAIGN_HISTORY')
                require(state['consumed_slots']==3 and state['held_usd']=='0.085',code='CAMPAIGN_HISTORY')
            require(origin['evidence_inventory_sha256']==state['inventory_sha256'] and origin['terminal_event_sha256']==state['terminal_hash'] and state['halted'],code='CAMPAIGN_HISTORY')
            summaries[name]={k:state[k] for k in ['inventory_sha256','terminal_hash','plan_sha256']}
            summaries[name]['identities']=sorted(state['identities']);consumed.update(state['identities'])
        return summaries,consumed
    def snapshot(self):
        from .core import digest,canonical
        summaries,_=self.previous()
        return digest(canonical(summaries))
    def verify(self,slot):
        from .core import require
        if self.spec is None:return
        self.plan.unchanged();_,consumed=self.previous()
        require(identity(slot) not in consumed,code='CROSS_CAMPAIGN_DUPLICATE')


def validate_third(plan):
    """Exactly original slots 06–16; separate sealed location policy and budget."""
    from .core import Plan, require, money
    from .result_policy import LOCATION_POLICY, binding
    original=Plan(by_id('demo-review-campaign-v1').plan_path)
    d=plan.data
    require(d['campaign_id']=='demo-review-campaign-v3' and d['schema_version']=='demo-campaign-planning-2.0' and d['kind']=='planning_only' and d['status']=='prepared_not_executable' and d['execution_authorized'] is False,code='CAMPAIGN_REGISTRY')
    require(d['result_policy']==LOCATION_POLICY,code='CAMPAIGN_REGISTRY')
    require(d['requests']==original.slots[5:] and d['cases']==[c for c in original.data['cases'] if c['pr_number']>=18],code='CAMPAIGN_REGISTRY')
    expected={**original.limits,'max_requests':11,'requests_by_provider':{'openai':3,'claude':3,'gemini':5},'campaign_ceiling_usd':'0.20'}
    require(d['limits']==expected and d['pricing']==original.data['pricing'] and d['sdk_versions']==original.data['sdk_versions'],code='CAMPAIGN_REGISTRY')
    require(d['totals']=={'proposed_reservation_holds_usd':'0.169','proposed_campaign_ceiling_usd':'0.20'},code='CAMPAIGN_REGISTRY')
    require(set(d['origins'])==set(plan.spec.predecessors),code='CAMPAIGN_REGISTRY')
    plan.limits=d['limits'];plan.slots=d['requests'];plan.cases={c['pr_number']:c for c in d['cases']}
    require(set(d['result_bindings'])=={str(n) for n in plan.cases},code='INPUT_BINDING')
    require(len({identity(s) for s in plan.slots})==11,code='CAMPAIGN_REGISTRY')
    for slot in plan.slots:binding(plan,slot)
    require(sum(money(s['per_request_reservation_ceiling_usd']) for s in plan.slots)==money('0.169'),code='CAMPAIGN_REGISTRY')
    plan.result_policy=LOCATION_POLICY
