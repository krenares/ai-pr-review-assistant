"""Dry-run by default. No live execution without a scoped approval artifact."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from harness.core import ROOT,FrozenInputs,Authorization,SafetyError,require,read_json,harness_hash

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch',choices=['remaining-'+str(i) for i in range(1,7)])
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--authorization-template',action='store_true')
    parser.add_argument('--inspect-state',action='store_true')
    parser.add_argument('--authorization',type=Path)
    parser.add_argument('--run-id',default='pilot-1')
    parser.add_argument('--close-incomplete',action='store_true',help='Plan terminal Batch 5 closure; no analyzer execution')
    parser.add_argument('--closure-authorization',type=Path)
    parser.add_argument('--apply-closure',action='store_true',help='Publish approved closure only; never execute analyzers')
    args=parser.parse_args()
    try:
        require(not (args.apply_closure or args.closure_authorization) or args.close_incomplete,'Closure options require --close-incomplete')
        require(not args.close_incomplete or args.batch=='remaining-5','Closure requires the exact historical Batch 5')
        if args.batch:
            from harness.batch_cli import main as batch_main
            return batch_main(args)
        frozen=FrozenInputs()
        if args.inspect_state:
            path=ROOT/'evaluation/.runs/pilot-1/ledger.json'
            if not path.exists():print('No live pilot ledger exists.');return 0
            state=read_json(path)
            require(isinstance(state.get('jobs'),dict))
            require(all(j.get('case_id') in frozen.cases and j.get('analyzer') in ['OpenAI','Anthropic','Gemini','Semgrep'] for j in state['jobs'].values()))
            print(json.dumps(dict(halted=state.get('halted'),jobs=[dict(case_id=j['case_id'],analyzer=j['analyzer'],status='unknown_outcome' if j['status'] in ['reserved','dispatching'] else j['status'],provider_attempts=j['provider_attempts'],scan_attempts=j['scan_attempts']) for j in state['jobs'].values()])))
            return 0
        if args.authorization_template:
            from harness.adapters import sdk_versions
            from harness.core import CASES,ANALYZERS
            template=dict(acknowledgment='',approval_id=None,dataset_commit='8cbf94135099cf8c8e10115bc425068405936ffd',pilot_manifest_hash=frozen.manifest_hash,harness_hash=harness_hash(),expires_at_utc=None,case_ids=list(CASES),analyzers=list(ANALYZERS),limits=frozen.manifest['limits'],max_requests=dict(OpenAI=2,Anthropic=2,Gemini=2,Semgrep=2),models=frozen.manifest['proposed_models'],returned_models={p:[] for p in ['OpenAI','Anthropic','Gemini']},sdk_versions=sdk_versions(),model_access_confirmed=False,billing_bound_confirmed=False,max_spend_usd=None,pricing={})
            print(json.dumps(template,indent=2));return 0
        if not args.execute:
            from harness.planning import dry_run_summary
            print(json.dumps(dry_run_summary(frozen)))
            return 0
        require(args.authorization is not None,'Separate explicit approval artifact required')
        require(args.authorization.resolve().is_relative_to(ROOT/'evaluation/.runs'),'Authorization must remain in ignored project-local storage')
        require(all(os.getenv(k,'false').strip().lower() in ['false','0',''] for k in ['OPENAI_ANALYSIS_ENABLED','ANTHROPIC_ANALYSIS_ENABLED','GEMINI_ANALYSIS_ENABLED']),'Global provider flags must remain disabled')
        import re
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.run_id))
        require(args.authorization.stat().st_mode & 0o077 == 0,'Approval file must have private permissions')
        auth=Authorization(read_json(args.authorization),frozen)
        from harness.adapters import sdk_versions
        require(auth.data.get('sdk_versions')==sdk_versions(),'SDK version approval required')
        from harness.runner import Runner
        asyncio.run(Runner(frozen,auth,ROOT/'evaluation/.runs/pilot-1',args.run_id).run())
        print('Approved bounded pilot completed; results are in ignored local storage.')
        return 0
    except Exception:
        print('Pilot blocked/stopped. No automatic retry; review safe local state. Credential/provider details withheld.')
        return 1
if __name__=='__main__':raise SystemExit(main())
