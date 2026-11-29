"""Single-use serial orchestration. All side effects are injected and audited."""
import asyncio
import sys
import time
from uuid import UUID
from .core import Journal, SafetyError, ROOT, require, money, digest, canonical
from .diagnostics import diagnostic, quiet_execution
from .campaigns import Coordinator


def cost(plan,slot,usage):
    require(isinstance(usage,dict),'Usage unavailable',code='USAGE_UNAVAILABLE')
    for k in ['input_tokens','output_tokens','total_tokens']:
        require(type(usage.get(k)) is int and usage[k]>=0,'Invalid usage',code='USAGE_INVALID')
    require(usage['total_tokens']==usage['input_tokens']+usage['output_tokens'],'Inconsistent usage',code='USAGE_INCONSISTENT')
    require(usage['input_tokens']<=10000 and usage['output_tokens']<=3000,'Token bound exceeded',code='USAGE_LIMIT')
    price=plan.data['pricing']['models'][slot['model']]
    amount=(usage['input_tokens']*money(price['input_rate'])*money(price['reservation_input_cost_multiplier'])+usage['output_tokens']*money(price['output_rate']))/1000000
    require(amount<=money(slot['per_request_reservation_ceiling_usd']),'Cost bound exceeded',code='COST_LIMIT')
    return str(amount)


def evidence(plan,slot,value):
    case=plan.cases[slot['pr_number']]
    keys=['base_sha','head_sha','payload_sha256','patch_sha256']
    require(all(value.get(k)==slot[k] for k in keys),'Request revision/payload drift',code='INPUT_BINDING')
    require(all(value.get(k)==case[k] for k in ['merge_base_sha','baseline_sha256','head_sha256','canonical_diff_sha256']),'Source or canonical diff drift',code='INPUT_BINDING')
    require(value.get('diff_characters')==slot['diff_characters'] and value.get('files')==1 and value.get('partial') is False,'Incomplete input',code='INPUT_COVERAGE')
    from .result_policy import enabled, binding
    if enabled(plan):require(value.get('result_binding')==binding(plan,slot), 'Verified input location binding changed', code='INPUT_BINDING')
    require(type(value.get('input_byte_basis')) is int and value['input_byte_basis']<=10000,'Input bound unavailable',code='INPUT_LIMIT')


def result_valid(plan,slot,analysis,observed):
    require(isinstance(analysis,dict) and set(analysis)<={'repository','number','summary','findings','model','usage','coverage','disclaimer'},'Unexpected result fields',code='RESULT_SCHEMA')
    require(observed.get('http_status')==200,'Unexpected HTTP status',code='PROVIDER_HTTP')
    require(observed.get('model')==slot['model'],'Unexpected returned model',code='MODEL_IDENTITY')
    sys.path.insert(0,str(ROOT/'backend'))
    from review_schemas import AnalysisResponse
    from review_common import SENSITIVE_CONTENT
    from .result_policy import enabled, raw_schema, validate
    if enabled(plan):raw_schema(analysis)
    try:r=AnalysisResponse.model_validate(analysis, strict=enabled(plan))
    except Exception:raise SafetyError('Invalid structured result',code='RESULT_SCHEMA') from None
    def sensitive(value):
        # Scan unescaped fields too: JSON serialization escapes double quotes.
        if isinstance(value,str):return bool(SENSITIVE_CONTENT.search(value))
        if isinstance(value,dict):return any(sensitive(k) or sensitive(v) for k,v in value.items())
        if isinstance(value,list):return any(sensitive(v) for v in value)
        return False
    require(not SENSITIVE_CONTENT.search(r.model_dump_json()) and not sensitive(r.model_dump()),'Sensitive output withheld',code='RESULT_SENSITIVE')
    require(r.model==slot['model'],'Unexpected normalized model',code='MODEL_IDENTITY')
    require(r.repository=='krenares/ai-pr-review-test-cases' and r.number==slot['pr_number'],'Result identity mismatch',code='RESULT_IDENTITY')
    if enabled(plan):validate(plan,slot,r,observed)
    else:
        require(not r.coverage.warnings,'Coverage warnings',code='FINDING_LOCATION' if 'An unreliable diff line reference was removed.' in r.coverage.warnings else 'COVERAGE_WARNINGS')
        require(not r.coverage.partial and not r.coverage.skipped_files and r.coverage.files_not_retrieved==0 and r.coverage.total_files==1 and len(r.coverage.analyzed_files)==1,'Incomplete analysis',code='COVERAGE_INCOMPLETE')
    require(r.coverage.diff_characters==slot['diff_characters'],code='DIFF_COVERAGE')
    require(all(f.file_path in r.coverage.analyzed_files for f in r.findings),code='FINDING_LOCATION')
    require(isinstance(observed.get('usage'),dict),'Usage unavailable',code='USAGE_UNAVAILABLE')
    require(r.usage is not None and r.usage.output_tokens==observed['usage']['output_tokens'] and r.usage.input_tokens<=observed['usage']['input_tokens'],'Usage mismatch',code='USAGE_INCONSISTENT')
    return cost(plan,slot,observed['usage'])


@quiet_execution
async def execute(plan,approval,runtime_factory,*,sleep=asyncio.sleep,clock=time.monotonic):
    """Never called by dry-run. No restart/resume or alternative run ID exists."""
    journal=Journal(plan)
    coordinator=Coordinator(plan)
    with coordinator.locked(), journal.locked():
        require(not journal.claim.exists() and not journal.home.exists(),'Campaign already consumed/uncertain; no resume',code='CAMPAIGN_ALREADY_CONSUMED')
        approval.validate()
        runtime=runtime_factory(plan)
        key=None;last=None;failure=None;failure_diagnostic=None;stage='disabled_check'
        try:
            await runtime.ensure_disabled()
            stage='journal';journal.begin(approval)
            for slot in plan.slots:
                key=slot['request_id'];stage='authorization';approval.validate()
                stage='disabled_check';await runtime.ensure_disabled()
                stage='readiness';await runtime.check_ready(slot)
                stage='duplicate_check'
                require(not await runtime.existing_review(slot),'Existing saved review prevents duplicate',code='DUPLICATE_REVIEW')
                coordinator.verify(slot)
                stage='input_preparation';prepared=await runtime.prepare(slot)
                stage='input_validation';evidence(plan,slot,prepared)
                stage='reservation';journal.reserve(slot)  # Full hold fsynced before dispatch.
                if last is not None:
                    stage='cooldown';await sleep(max(0,15-(clock()-last)))
                stage='authorization';approval.validate()
                stage='disabled_check';await runtime.ensure_disabled()
                stage='readiness';await runtime.check_ready(slot)
                stage='duplicate_check'
                require(not await runtime.existing_review(slot),'Duplicate appeared before dispatch',code='DUPLICATE_REVIEW')
                stage='revision_check';await runtime.recheck(slot)
                stage='authorization';approval.validate()
                stage='duplicate_check';coordinator.verify(slot)
                stage='journal';journal.append('dispatch',key,{})
                def capture(kind,data):
                    nonlocal stage
                    previous_stage=stage
                    # Keep usage durable even if approval expires while in flight.
                    if kind=='outgoing':
                        if plan.spec and plan.spec.predecessors:
                            stage='disabled_check';runtime.assert_exclusive()
                        stage='duplicate_check';coordinator.verify(slot)
                        stage='authorization';approval.validate()
                    stage='journal';journal.append(kind,key,data)
                    if kind=='observed':
                        stage='authorization';approval.validate()
                    stage=previous_stage
                last=clock()
                stage='provider_generation';analysis=await runtime.generate(slot,capture)
                stage='result_validation'
                require(journal.events[-1]['kind']=='observed','No durable provider observation',code='OBSERVATION_MISSING')
                observed=journal.events[-1]['data']
                amount=result_valid(plan,slot,analysis,observed)
                stage='journal';journal.append('provider_result',key,analysis)
                stage='disabled_check';await runtime.ensure_disabled()
                stage='revision_check';await runtime.recheck(slot)
                stage='readiness';await runtime.check_ready(slot)
                stage='duplicate_check'
                require(not await runtime.existing_review(slot),'Duplicate appeared before persistence',code='DUPLICATE_REVIEW')
                stage='authorization';approval.validate()
                stage='persistence';review_id=str(await runtime.persist(slot,analysis))
                stage='persistence_verification'
                try:valid_id=str(UUID(review_id))==review_id
                except (ValueError,TypeError,AttributeError):valid_id=False
                require(valid_id,'Invalid persisted review ID',code='PERSISTENCE_ID')
                require(await runtime.verify_saved(slot,analysis,review_id),'Persistence verification failed',code='PERSISTENCE_VERIFICATION')
                stage='journal';journal.append('completed',key,{'review_id':review_id,'conservative_usage_cost_usd':amount,'usage':observed['usage']})
            stage='disabled_check';await runtime.ensure_disabled()
            stage='completion';journal.append('finish',None,{})
        except BaseException as error:
            failure=error;failure_diagnostic=diagnostic(error,stage)
            if journal.home.exists() and journal.events and not any(e['kind'] in {'halt','finish'} for e in journal.events):
                try:journal.append('halt',key,failure_diagnostic)
                except BaseException:pass  # Storage failure never releases claim or receipts.
        finally:
            try:await runtime.close_disabled()
            except BaseException as error:
                if failure is None:failure=error;failure_diagnostic=diagnostic(error,'cleanup')
        if failure is not None:
            error=SafetyError('Campaign stopped; consumed holds retained. Inspect private journal.',code=failure_diagnostic['code'])
            error.failure_stage=failure_diagnostic['stage']
            raise error from None
        return journal.check()
