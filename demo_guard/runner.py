"""Single-use serial orchestration. All side effects are injected and audited."""
import asyncio
import sys
import time
from uuid import UUID
from .core import Journal, SafetyError, ROOT, require, money, digest, canonical


def cost(plan,slot,usage):
    require(isinstance(usage,dict),'Usage unavailable')
    for k in ['input_tokens','output_tokens','total_tokens']:
        require(type(usage.get(k)) is int and usage[k]>=0,'Invalid usage')
    require(usage['total_tokens']==usage['input_tokens']+usage['output_tokens'],'Inconsistent usage')
    require(usage['input_tokens']<=10000 and usage['output_tokens']<=3000,'Token bound exceeded')
    price=plan.data['pricing']['models'][slot['model']]
    amount=(usage['input_tokens']*money(price['input_rate'])*money(price['reservation_input_cost_multiplier'])+usage['output_tokens']*money(price['output_rate']))/1000000
    require(amount<=money(slot['per_request_reservation_ceiling_usd']),'Cost bound exceeded')
    return str(amount)


def evidence(plan,slot,value):
    case=plan.cases[slot['pr_number']]
    keys=['base_sha','head_sha','payload_sha256','patch_sha256']
    require(all(value.get(k)==slot[k] for k in keys),'Request revision/payload drift')
    require(all(value.get(k)==case[k] for k in ['merge_base_sha','baseline_sha256','head_sha256','canonical_diff_sha256']),'Source or canonical diff drift')
    require(value.get('diff_characters')==slot['diff_characters'] and value.get('files')==1 and value.get('partial') is False,'Incomplete input')
    require(type(value.get('input_byte_basis')) is int and value['input_byte_basis']<=10000,'Input bound unavailable')


def result_valid(plan,slot,analysis,observed):
    require(isinstance(analysis,dict) and set(analysis)<={'repository','number','summary','findings','model','usage','coverage','disclaimer'},'Unexpected result fields')
    require(observed.get('http_status')==200 and observed.get('model')==slot['model'],'Unexpected response/model')
    sys.path.insert(0,str(ROOT/'backend'))
    from review_schemas import AnalysisResponse
    from review_common import SENSITIVE_CONTENT
    try:r=AnalysisResponse.model_validate(analysis)
    except Exception:raise SafetyError('Invalid structured result') from None
    require(not SENSITIVE_CONTENT.search(r.model_dump_json()),'Sensitive output withheld')
    require(r.model==slot['model'] and r.repository=='krenares/ai-pr-review-test-cases' and r.number==slot['pr_number'],'Result identity mismatch')
    require(not r.coverage.partial and not r.coverage.warnings and not r.coverage.skipped_files and r.coverage.files_not_retrieved==0 and r.coverage.total_files==1 and len(r.coverage.analyzed_files)==1,'Incomplete analysis')
    require(r.coverage.diff_characters==slot['diff_characters'])
    require(all(f.file_path in r.coverage.analyzed_files for f in r.findings))
    require(r.usage is not None and r.usage.output_tokens==observed['usage']['output_tokens'] and r.usage.input_tokens<=observed['usage']['input_tokens'],'Usage mismatch')
    return cost(plan,slot,observed['usage'])


async def execute(plan,approval,runtime_factory,*,sleep=asyncio.sleep,clock=time.monotonic):
    """Never called by dry-run. No restart/resume or alternative run ID exists."""
    journal=Journal(plan)
    with journal.locked():
        require(not journal.claim.exists() and not journal.home.exists(),'Campaign already consumed/uncertain; no resume')
        approval.validate()
        runtime=runtime_factory(plan)
        key=None;last=None;failure=None
        try:
            await runtime.ensure_disabled()
            journal.begin(approval)
            for slot in plan.slots:
                key=slot['request_id'];approval.validate()
                await runtime.ensure_disabled();await runtime.check_ready(slot)
                require(not await runtime.existing_review(slot),'Existing saved review prevents duplicate')
                prepared=await runtime.prepare(slot);evidence(plan,slot,prepared)
                journal.reserve(slot)  # Full hold and second receipt are fsynced first.
                if last is not None:
                    await sleep(max(0,15-(clock()-last)))
                approval.validate();await runtime.ensure_disabled();await runtime.check_ready(slot)
                require(not await runtime.existing_review(slot),'Duplicate appeared before dispatch')
                # Reverify current PR pointers, then transmit the already hash-checked immutable input.
                await runtime.recheck(slot)
                approval.validate()
                journal.append('dispatch',key,{})
                def capture(kind,data):
                    # Expiry can prohibit dispatch, but must not erase usage already returned.
                    if kind=='outgoing':approval.validate()
                    journal.append(kind,key,data)
                    if kind=='observed':approval.validate()
                last=clock()
                analysis=await runtime.generate(slot,capture)
                require(journal.events[-1]['kind']=='observed','No durable provider observation')
                observed=journal.events[-1]['data']
                amount=result_valid(plan,slot,analysis,observed)
                journal.append('provider_result',key,analysis)
                await runtime.ensure_disabled();await runtime.recheck(slot);await runtime.check_ready(slot)
                require(not await runtime.existing_review(slot),'Duplicate appeared before persistence')
                approval.validate()
                review_id=str(await runtime.persist(slot,analysis))
                require(str(UUID(review_id))==review_id,'Invalid persisted review ID')
                require(await runtime.verify_saved(slot,analysis,review_id),'Persistence verification failed')
                journal.append('completed',key,{'review_id':review_id,'conservative_usage_cost_usd':amount,'usage':observed['usage']})
            await runtime.ensure_disabled()
            journal.append('finish',None,{})
        except BaseException as error:
            failure=error
            if journal.home.exists() and journal.events and not any(e['kind'] in {'halt','finish'} for e in journal.events):
                # Never log exception messages, provider bodies, credentials or source payloads.
                try:journal.append('halt',key,{'category':type(error).__name__})
                except BaseException:pass  # Broken storage stays fail-closed via claim + receipts.
        finally:
            try:await runtime.close_disabled()
            except BaseException as error:
                if failure is None:failure=error
        if failure is not None:raise SafetyError('Campaign stopped; consumed holds retained. Inspect private journal.') from None
        return journal.check()
