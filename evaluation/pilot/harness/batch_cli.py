"""One selected batch only, dry by default; no dotenv or production app imports."""
import asyncio
import json
import os
import re
from .core import ROOT, require, checked_path, read_json, harness_hash
from .batches import BatchInputs, BatchAuthorization, authorization_template, CAMPAIGN_ID
from .planning import validate_summary


def main(args):
    frozen=BatchInputs(args.batch)
    if getattr(args,'close_incomplete',False):
        require(not args.execute and not args.authorization and not args.inspect_state and not args.authorization_template,'Closure cannot be combined with execution or other modes')
        from .campaign import CAMPAIGN_DIRECTORY
        from .recovery import closure_template,close_incomplete
        if args.closure_authorization is None:
            require(not args.apply_closure,'Separate explicit closure approval required')
            print(json.dumps(closure_template(frozen,CAMPAIGN_DIRECTORY),indent=2))
        else:
            print(json.dumps(close_incomplete(frozen,CAMPAIGN_DIRECTORY,args.closure_authorization,apply=args.apply_closure)))
        return 0
    if args.inspect_state:
        path=ROOT/'evaluation/.runs'/CAMPAIGN_ID/'ledger.json'
        if not path.exists():print('No remaining campaign ledger exists.');return 0
        state=read_json(path)
        from .campaign import CAMPAIGN_DIRECTORY
        from .recovery import verified_closures
        closed=verified_closures(CAMPAIGN_DIRECTORY,frozen,state)
        print(json.dumps(dict(campaign_id=CAMPAIGN_ID,halted=state.get('halted'),batches={k:dict(stored_status=v['status'],effective_status='incomplete_closed' if k in closed else v['status']) for k,v in state['batches'].items()},jobs=[dict(case_id=j['case_id'],analyzer=j['analyzer'],status=j['status'],provider_attempts=j['provider_attempts'],scan_attempts=j['scan_attempts']) for j in state['jobs'].values()])))
        return 0
    if args.authorization_template:
        print(json.dumps(authorization_template(frozen),indent=2));return 0
    if not args.execute:
        summary=dict(schema_version='2.0',record_type='planning_summary',execution_status='not_executed',mode='dry-run',cases=list(frozen.case_ids),jobs=8,paid_requests=0,scans=0,request_reservations=0,reserved_spend_usd='0',dataset_verified=True,harness_hash=harness_hash(),batch_manifest_hash=frozen.manifest_hash,campaign_manifest_hash=frozen.campaign_hash,batch_id=frozen.batch_id,campaign_id=CAMPAIGN_ID,live_ready=False,reason='One selected batch plan only; separate scoped approval, fresh pricing and readiness audit required.')
        validate_summary(summary,'evaluation/batches/dry_run_summary.schema.json')
        print(json.dumps(summary));return 0
    require(args.authorization is not None,'Separate selected-batch approval artifact required')
    given=args.authorization.absolute()
    require(given.is_relative_to(ROOT/'evaluation/.runs'),'Authorization outside private result storage')
    path=checked_path(ROOT,str(given.relative_to(ROOT)))
    for parent in path.parents:
        if parent==ROOT/'evaluation':break
        require(parent.stat().st_mode & 0o077==0,'Authorization parent permissions unsafe')
    require(path.is_file() and path.stat().st_mode & 0o777==0o600,'Authorization must be a private regular file')
    require(all(os.getenv(k,'false').strip().lower() in ['false','0',''] for k in ['OPENAI_ANALYSIS_ENABLED','ANTHROPIC_ANALYSIS_ENABLED','GEMINI_ANALYSIS_ENABLED']),'Production analysis flags must stay false')
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.run_id))
    auth=BatchAuthorization(read_json(path),frozen)
    from .campaign import BatchRunner
    run_id=frozen.batch_id if args.run_id=='pilot-1' else args.run_id
    asyncio.run(BatchRunner(frozen,auth,run_id).run())
    print('Selected authorized batch completed. No other batch was started.')
    return 0
