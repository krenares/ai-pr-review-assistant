"""Default dry-run performs no network, DB access, env loading or ledger creation."""
import argparse
import asyncio
import json
from .diagnostics import diagnostic
from .campaigns import Coordinator
from .core import Plan, Approval, Journal, PRODUCTION_PLAN, fingerprint, versions, digest, canonical, SafetyError


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--plan',required=True)
    parser.add_argument('--authorization')
    parser.add_argument('--campaign',help='Explicit registered campaign ID; required for execution')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--inspect',action='store_true')
    args=parser.parse_args()
    stage='preflight'
    try:
        p=Plan(args.plan)
        if args.campaign is not None and args.campaign!=p.campaign_id:raise SafetyError('Campaign/manifest selection mismatch',code='CAMPAIGN_REGISTRY')
        if not args.execute:
            j=Journal(p)
            result={'mode':'dry-run','plan_path':str(p.path),'ledger_directory':str(p.directory/'execution'),'plan_sha256':p.hash,'guard_sha256':fingerprint(),'sdk_versions':versions(),
                'pricing_sha256':digest(canonical(p.data['pricing']['models'])),'campaign_id':p.campaign_id,'result_policy':p.result_policy,'requests':p.maximum,'maximum_usd':p.ceiling,
                'reserved_request_ceilings_usd':p.holds,'provider_requests':0,'new_reservations':0,'enabled_flags':0}
            if p.spec and p.spec.predecessors:
                result['ordered_requests_sha256']=digest(canonical(p.slots))
                result['previous_campaigns_sha256']=Coordinator(p).snapshot()
            if args.inspect:result['journal']=j.load() if j.claim.exists() else 'not_created'
            print(json.dumps(result));return 0
        if args.inspect or not args.authorization:raise SafetyError('Separate explicit authorization is required')
        if not p.spec or args.campaign!=p.campaign_id or not p.spec.executable:raise SafetyError('Registered campaign selection is required',code='CAMPAIGN_READ_ONLY')
        stage='authorization';approval=Approval(args.authorization,p)
        from .runner import execute
        from .runtime import Runtime
        result=asyncio.run(execute(p,approval,Runtime))
        print(json.dumps({'status':'completed','accounting':result}));return 0
    except BaseException as error:
        print(json.dumps({'status':'blocked',**diagnostic(error,getattr(error,'failure_stage',stage)),'message':'No retry or resume. Inspect private evidence; secret diagnostics are withheld.'}));return 1

if __name__=='__main__':raise SystemExit(main())
