"""Self-contained synthetic plan/approvals; never depend on private pilot files."""
from pathlib import Path
from datetime import timedelta
from decimal import Decimal
from uuid import UUID
import json
from demo_guard import core


def plan_file(directory):
    paths=list(core.PAIRS.items());requests=[];cases=[]
    models={'openai':'gpt-6-luna','claude':'claude-haiku-5-5','gemini':'gemini-3.6-flash'}
    prices={}
    i=0
    for n,providers in paths:
        case=dict(pr_number=n,base_sha='a'*40,head_sha='b'*40,merge_base_sha='a'*40,baseline_sha256='c'*64,head_sha256='d'*64,canonical_diff_sha256='e'*64,payload_sha256=core.digest(b'{}'),patch_sha256='f'*64,changed_files=1,draft=True,state='open',base_branch=f'demo/base/{n}',head_branch=f'demo/head/{n}')
        cases.append(case)
        for provider in providers:
            i+=1;model=models[provider]
            # Synthetic ceilings preserve the approved aggregate exactly.
            hold={'openai':'0.010','claude':'0.010','gemini':'0.027'}[provider]
            prices[model]=dict(provider=provider,input_rate='0.10',output_rate='0.50',reservation_input_cost_multiplier='2',reservation_usd=hold)
            requests.append(dict(request_id=f'DEMO-REVIEW-{i:02}',pr_number=n,provider=provider,model=model,url=f'https://github.com/krenares/ai-pr-review-test-cases/pull/{n}',returned_model_allowlist=[model],conservative_input_token_reservation_basis=10000,max_output_tokens_including_thinking=3000,full_eligible_file_coverage=True,diff_characters=50,per_request_reservation_ceiling_usd=hold,**{k:case[k] for k in ['base_sha','head_sha','payload_sha256','patch_sha256']}))
    data=dict(campaign_id=core.CAMPAIGN,schema_version='1.0',status='prepared_not_executable',execution_authorized=False,limits=dict(max_requests=16,requests_by_provider={'openai':5,'claude':5,'gemini':6},max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0,fallbacks=0,continuations=0,concurrency=1,cooldown_seconds=15,campaign_ceiling_usd='0.30'),requests=requests,cases=cases,pricing={'models':prices},sdk_versions=core.versions())
    directory.chmod(0o700);path=directory/'plan.json';write(path,data);seal(path);return path

def write(path,value):path.write_text(json.dumps(value));path.chmod(0o600)
def seal(path):path.with_suffix('.sha256').write_text(core.digest(path.read_bytes())+'  '+path.name);path.with_suffix('.sha256').chmod(0o600)
def approval(path,plan):
    data=dict(plan_path=str(plan.path),ledger_directory=str(plan.directory/'execution'),scope='execute_demo_campaign',approved=True,operator_confirmed=True,budget_not_invoice_cap_ack=True,campaign_id=core.CAMPAIGN,plan_sha256=plan.hash,guard_sha256=core.fingerprint(),maximum_usd='0.30',max_requests=16,sdk_versions=core.versions(),pricing_sha256=core.digest(core.canonical(plan.data['pricing']['models'])),created_at=(core.now()-timedelta(seconds=1)).isoformat(),expires_at=(core.now()+timedelta(hours=1)).isoformat(),pricing_checked_at=core.stamp())
    write(path,data);return core.Approval(path,plan)

def observation(slot):return {'http_status':200,'model':slot['model'],'usage':dict(input_tokens=20,output_tokens=10,total_tokens=30)}
def analysis(slot):return dict(repository='krenares/ai-pr-review-test-cases',number=slot['pr_number'],summary='Synthetic complete review.',findings=[],model=slot['model'],usage=dict(input_tokens=20,output_tokens=10,total_tokens=30),coverage=dict(total_files=1,analyzed_files=['demos/toy.py'],skipped_files=[],files_not_retrieved=0,diff_characters=50,partial=False,warnings=[]))

class FakeRuntime:
    def __init__(self,plan):self.plan=plan;self.generated=[];self.saved=[];self.closed=False;self.duplicate=False;self.drift=False;self.persist_failure=False;self.verify_failure=False;self.wrong_model=False;self.bad_usage=False;self.crash=False;self.invalid_ready=False
    def assert_exclusive(self):pass
    async def ensure_disabled(self):pass
    async def check_ready(self,slot):
        if self.invalid_ready:raise core.SafetyError('Configuration unavailable')
    async def existing_review(self,slot):return self.duplicate
    async def prepare(self,slot):
        c=self.plan.cases[slot['pr_number']]
        return {**c,'diff_characters':slot['diff_characters'],'files':1,'partial':False,'input_byte_basis':4000,'head_sha':'0'*40 if self.drift else slot['head_sha']}
    async def recheck(self,slot):pass
    async def generate(self,slot,capture):
        self.generated.append(slot['request_id'])
        capture('outgoing',dict(body_sha256='1'*64,payload_sha256=slot['payload_sha256'],wire_bytes=4000))
        if self.crash:raise KeyboardInterrupt()
        o=observation(slot)
        if self.wrong_model:o['model']='unexpected-model'
        if self.bad_usage:o['usage']=None
        capture('observed',o)
        return analysis(slot)
    async def persist(self,slot,result):
        if self.persist_failure:raise RuntimeError('synthetic private error')
        self.saved.append(slot['request_id']);return UUID(int=len(self.saved))
    async def verify_saved(self,*args):return not self.verify_failure
    async def close_disabled(self):self.closed=True
