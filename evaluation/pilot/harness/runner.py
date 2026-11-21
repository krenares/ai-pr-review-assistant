"""Sequential execution and results capture; mocks use the same service paths."""
import asyncio
from datetime import datetime,timezone
from decimal import Decimal
import json
import subprocess
import time
from . import core
from .core import ROOT,FROZEN,CASES,PROVIDERS,ORDER,Authorization,Ledger,SafetyError,require,digest,atomic,read_json,utc


def validate_result(record,root=ROOT,schema_path='evaluation/pilot/run_result.schema.json'):
    command=[root/'backend/.tools/semgrep/bin/python','-B',root/'evaluation/pilot/harness/validate_record.py',root/schema_path]
    p=subprocess.run([str(x) for x in command],input=json.dumps(record).encode(),capture_output=True,timeout=10,env={'PATH':'/usr/bin:/bin','LANG':'C','PYTHONDONTWRITEBYTECODE':'1'})
    require(p.returncode==0,'Result schema validation failed')


def empty_usage(static=False):
    return dict(source='not_applicable' if static else 'unavailable',input_tokens=None,output_tokens=None,response_tokens=None,thinking_tokens=None,total_tokens=None,cached_input_tokens=None,cache_creation_input_tokens=None,output_includes_thinking=None,notes='No measured usage available.' if not static else 'Local scanner; no provider token usage.')


def new_record(frozen,cid,provider,run_id):
    m=frozen.manifest;c=frozen.cases[cid]['meta'];static=provider=='Semgrep'
    record=dict(schema_version='1.0',run_id=run_id,job_id=cid+'--'+provider,case_id=cid,analyzer=provider,attempt=1,dataset_commit=FROZEN,dataset_manifest_sha256=m['dataset_manifest_sha256'],ground_truth_sha256=m['ground_truth_sha256'],pr_url=c['pr_url'],expected_head_sha=c['head_sha'],expected_base_sha=c['base_sha'],analyzed_head_sha=None,analyzed_baseline_sha=None,input_snapshot_sha256=None,provider_payload_sha256=None,instruction_sha256=None,output_schema_sha256=None,sdk_versions={},requested_model=None if static else m['proposed_models'][provider],returned_model=None,engine_version=None,rules_sha256=None,status='reserved',revision_binding='not_verified',finding_surface='application_service_output',summary=None,findings=None,
        coverage=dict(status='not_run',analyzed_paths=[],skipped_files=[],baseline_status='not_run',partial=None,warnings=[],declared_service_coverage=None),timing=dict(started_at_utc=None,ended_at_utc=None,duration_seconds=None),usage=empty_usage(static),cost=dict(status='not_applicable' if static else 'unavailable',estimate=None,currency=None,pricing_source=None,pricing_as_of=None,calculation_notes='No reliable cost recorded.'),
        request_accounting=dict(reserved_before_dispatch=True,provider_http_attempts=0,semgrep_scan_subprocesses=0,github_gets=0,provider_request_id=None,automatic_retries=0),safe_error=None,adjudication=dict(status='not_reviewed',reviewer=None,matches=[],notes='No automated ground-truth matching or scoring performed.'))
    if hasattr(frozen,'batch_id'):
        record.update(schema_version='2.0',batch_id=frozen.batch_id,campaign_id=frozen.campaign_id,batch_manifest_sha256=frozen.manifest_hash,campaign_manifest_sha256=frozen.campaign_hash,research_plan_commit=frozen.plan_commit,harness_sha256=core.harness_hash())
    return record


def finding_record(value,index,side='head',static=False):
    return dict(finding_id=f'{side}-{index}',original_id=None,revision_side=side,file_path=value['file_path'],rule_id=value.get('rule_id'),severity=value.get('severity'),original_severity=value.get('original_severity'),category=value.get('category'),title=value.get('title'),explanation=value.get('explanation',value.get('message','')),recommendation=value.get('recommended_fix'),location=dict(coordinate_system='source_file' if static else 'patch_position' if value.get('diff_line') is not None else 'unknown',diff_line=value.get('diff_line'),start_line=value.get('start_line'),end_line=value.get('end_line'),start_column=value.get('start_column'),end_column=value.get('end_column')))


async def live_revision_check(meta):
    # Only invoked behind validated live authorization; four GET budget is external.
    import httpx
    async with httpx.AsyncClient(base_url='https://api.github.com',timeout=10,trust_env=False,follow_redirects=False) as client:
        response=await client.get(f'/repos/krenares/ai-pr-review-test-cases/pulls/{meta["pr_number"]}',headers={'Accept':'application/vnd.github+json','User-Agent':'capstone-bounded-pilot'})
        require(response.status_code==200,'Revision check unavailable')
        data=response.json()
        require(data.get('state')=='open' and data.get('draft') is True and data.get('changed_files')==1)
        return dict(head_sha=data['head']['sha'],base_sha=data['base']['sha'])


class Runner:
    def __init__(self,frozen,auth,directory,run_id,*,revision_check=live_revision_check,transports=None,scanner=None,key_loader=None,sleep=asyncio.sleep,ledger=None):
        self.frozen,self.auth,self.run_id=frozen,auth,run_id
        self.ledger=ledger if ledger is not None else Ledger(directory,auth,frozen);self.revision_check=revision_check;self.transports=transports;self.scanner=scanner;self.key_loader=key_loader;self.sleep=sleep
    async def revisions(self,phase):
        rows=[]
        for cid in getattr(self.frozen,'case_ids',CASES):
            meta=self.frozen.cases[cid]['meta'];self.ledger.github()
            value=await self.revision_check(meta)
            require(value==dict(head_sha=meta['head_sha'],base_sha=meta['base_sha']),'Remote revision drift')
            rows.append(dict(case_id=cid,phase=phase,checked_at=utc(),**value))
        atomic(self.ledger.directory/(phase+'-revisions.json'),rows)
    async def job(self,cid,provider):
        from . import adapters
        require(datetime.now(timezone.utc)<self.auth.expires,'Approval expired')
        # Recheck every frozen byte before reserving/dispatching; no mutable fallback.
        from .core import FrozenInputs
        self.frozen.revalidate()
        require(self.auth.data.get('harness_hash')==core.harness_hash(),'Executable harness changed')
        require(self.auth.data.get('sdk_versions')==adapters.sdk_versions(),'SDK versions changed')
        if hasattr(self.auth,'validate_dispatch'):self.auth.validate_dispatch()
        key=self.ledger.reserve(cid,provider);case=self.frozen.cases[cid];meta=case['meta'];r=new_record(self.frozen,cid,provider,self.run_id)
        r['timing']['started_at_utc']=utc();start=time.monotonic()
        try:
            if provider in PROVIDERS:
                credential=self.key_loader(provider) if self.key_loader else __import__('os').environ.get(adapters.KEY_NAMES[provider],'')
                delegate=self.transports[provider]() if self.transports is not None else adapters.httpx2.AsyncHTTPTransport(retries=0)
                result,capture=await adapters.ai_review(provider,case,self.auth,self.ledger,key,credential,delegate)
                require(result.usage is not None and capture.usage is not None,'Usage missing')
                r.update(returned_model=result.model,summary=result.summary,sdk_versions=adapters.sdk_versions(),analyzed_head_sha=meta['head_sha'],input_snapshot_sha256=meta['snapshot_sha256'],provider_payload_sha256=capture.evidence['semantic_payload_sha256'],instruction_sha256=capture.evidence['instruction_sha256'],output_schema_sha256=self.frozen.manifest['output_schema_sha256'],revision_binding='verified_frozen_replay_with_transport_capture',findings=[finding_record(f.model_dump(),i) for i,f in enumerate(result.findings)],usage=capture.usage)
                r['request_accounting']['provider_request_id']=capture.request_id
                coverage=result.coverage
                r['coverage']=dict(status='partial' if coverage.partial else 'full',analyzed_paths=coverage.analyzed_files,skipped_files=[x.model_dump() for x in coverage.skipped_files],baseline_status='not_applicable',partial=coverage.partial,warnings=coverage.warnings,declared_service_coverage=coverage.model_dump())
                r['status']='partial' if coverage.partial else 'completed'
                i,o=self.auth.rates[provider];cost=(Decimal(r['usage']['input_tokens'])*i+Decimal(r['usage']['output_tokens'])*o)/Decimal(1000000)
                require(cost<=self.auth.holds[provider],'Measured usage exceeded reserved financial hold')
                price=self.auth.data['pricing'][provider]
                r['cost']=dict(status='verified_estimate',estimate=float(cost),currency='USD',pricing_source=price['source'],pricing_as_of=price['verified_at_utc'],calculation_notes='Conservative upper estimate using approved maximum per-token rates, including cache/reasoning tiers; not an invoice. Unused hold is not recycled.')
                atomic(self.ledger.directory/(key+'.raw-findings.json'),dict(surface='provider_structured_pre_filter',review=adapters.safe(capture.raw_review,credential)))
            else:
                result,capture=await adapters.static_review(case,self.frozen,self.ledger,key,self.scanner)
                require(result.head_sha==meta['head_sha'] and result.baseline_sha==meta['merge_base_sha'])
                r.update(status='partial' if result.status=='partial' else 'completed',analyzed_head_sha=result.head_sha,analyzed_baseline_sha=result.baseline_sha,input_snapshot_sha256=meta['static_input_sha256'],revision_binding='verified_frozen_replay_with_transport_capture',engine_version=result.engine_version,rules_sha256=result.rules_sha256,findings=[finding_record(f.model_dump(),i,side,True) for side,values in [('head',result.findings),('baseline',result.baseline_findings)] for i,f in enumerate(values)])
                require(result.status in ['completed','partial'],'Static analysis unavailable')
                r['coverage']=dict(status='full' if result.status=='completed' else 'partial',analyzed_paths=[f.file_path for f in result.files if f.revision_side=='head' and f.status=='analyzed'],skipped_files=[dict(file_path=f.file_path,reason=f.reason or 'Unavailable') for f in result.files if f.status in ['skipped','error']],baseline_status=result.baseline_status,partial=result.status!='completed',warnings=result.warnings,declared_service_coverage=result.model_dump(mode='json'))
                atomic(self.ledger.directory/(key+'.raw-findings.json'),adapters.safe(dict(surface='scanner_normalized',findings=capture.raw)))
        except BaseException as error:
            status=getattr(error,'status_code',None)
            r['status']='timeout' if isinstance(error,(TimeoutError,asyncio.CancelledError)) or status==504 else 'blocked' if isinstance(error,SafetyError) else 'invalid_response' if status==502 or isinstance(error,(ValueError,TypeError)) else 'failed'
            r['findings']=None;r['safe_error']=dict(category=type(error).__name__,http_status=status if isinstance(status,int) else None,message='Analysis not completed; no retry. Inspect safe local evidence before any new approval.')
            r['cost']=dict(status='unavailable',estimate=None,currency=None,pricing_source=None,pricing_as_of=None,calculation_notes='Failure/uncertainty may still incur cost. Full financial hold remains consumed.')
            self.ledger.state['halted']=True
        finally:
            r['timing'].update(ended_at_utc=utc(),duration_seconds=time.monotonic()-start)
            j=self.ledger.state['jobs'][key]
            r['request_accounting'].update(provider_http_attempts=j['provider_attempts'],semgrep_scan_subprocesses=j['scan_attempts'])
            try:
                adapters.safe(r);validate_result(r,self.frozen.root,getattr(self.frozen,'schema_path','evaluation/pilot/run_result.schema.json'))
                atomic(self.ledger.directory/(key+'.result.json'),r)
            except BaseException:
                self.ledger.state['halted']=True;self.ledger.save();raise SafetyError('Result validation/storage failed; reservation remains uncertain') from None
            self.ledger.finish(key,r['status'] in ['completed','partial'])
        require(r['status'] in ['completed','partial'],'Pilot stopped after incomplete/failed job; no retry')
        return r
    async def run(self):
        from .adapters import KEY_NAMES
        import os
        # Preflight only after explicit live authorization (or mock test injection).
        # Missing credentials must not burn a reservation or trigger GitHub reads.
        require(all(bool((self.key_loader(p) if self.key_loader else os.environ.get(KEY_NAMES[p],'')).strip()) for p in PROVIDERS),'Provider credential not configured')
        with self.ledger.locked():
            self.ledger.begin_run()
            try:
                async with asyncio.timeout(600):
                    from .adapters import safe,sdk_versions
                    from .core import harness_hash
                    config=dict(dataset_commit=FROZEN,pilot_manifest_hash=self.frozen.manifest_hash,authorization_hash=self.auth.hash,harness_hash=harness_hash(),models=self.auth.data['models'],returned_models=self.auth.data['returned_models'],limits=self.auth.data['limits'],maximum_spend_usd=str(self.auth.maximum),maximum_requests=self.auth.data['max_requests'],sdk_versions=sdk_versions(),finding_surface='application_service_output',independent_expert_validation=False)
                    if hasattr(self.frozen,'batch_id'):
                        config.update(schema_version='2.0',batch_id=self.frozen.batch_id,campaign_id=self.frozen.campaign_id,batch_manifest_hash=config.pop('pilot_manifest_hash'),campaign_manifest_hash=self.frozen.campaign_hash,research_plan_commit=self.frozen.plan_commit)
                    atomic(self.ledger.directory/'run-configuration.json',safe(config))
                    await self.revisions('preflight')
                    results=[]
                    for index,(cid,provider) in enumerate(getattr(self.frozen,'order',ORDER)):
                        if index:await self.sleep(15)
                        results.append(await self.job(cid,provider))
                    await self.revisions('postflight')
                    atomic(self.ledger.directory/'run-summary.json',dict(run_id=self.run_id,status='completed',jobs=len(results),provider_requests=sum(j['provider_attempts'] for j in self.ledger.current_jobs().values()),scanner_invocations=sum(j['scan_attempts'] for j in self.ledger.current_jobs().values()),github_gets=self.ledger.current_github_gets(),model_pricing_assumptions='Operator-confirmed conservative billing bounds; not independent price verification.'))
                    self.ledger.complete_run()
                    return results
            except BaseException:
                self.ledger.state['halted']=True;self.ledger.save();raise
