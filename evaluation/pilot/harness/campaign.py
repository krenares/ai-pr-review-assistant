"""One fsynced campaign journal: cross-batch consumption never recycled."""
from contextlib import contextmanager
from decimal import Decimal
import fcntl
import os
from . import core
from .core import ROOT, Ledger, require, read_json, atomic, money, checked_path, utc, PROVIDERS, ANALYZERS, SafetyError
from .batches import BATCH_IDS, CAMPAIGN_ID

CAMPAIGN_DIRECTORY = ROOT/'evaluation/.runs'/CAMPAIGN_ID


class CampaignLedger(Ledger):
    def __init__(self,auth,frozen):
        directory=CAMPAIGN_DIRECTORY
        # Only a fixed campaign is used by the CLI; tests patch this constant privately.
        for existing in [directory.parent,directory]:
            require(not existing.is_symlink() and (not existing.exists() or existing.is_dir() and existing.stat().st_mode & 0o077==0),'Campaign directory permissions unsafe')
        super().__init__(directory,auth,frozen)
        self.campaign=directory
        self.directory=checked_path(frozen.root,str((directory/'batches'/frozen.batch_id).relative_to(frozen.root)))
    @contextmanager
    def locked(self):
        fd=os.open(self.campaign/'execution.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            require(os.fstat(fd).st_mode & 0o077==0,'Campaign lock permissions unsafe')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SafetyError('Another batch holds the campaign lock') from None
            if self.path.exists():
                require(self.path.stat().st_mode & 0o077==0,'Campaign ledger permissions unsafe')
                self.state=read_json(self.path)
                self.check()
                require(not self.state['halted'] and all(b['status']=='completed' or bid in self._closed_batches for bid,b in self.state['batches'].items()),'Prior failed or uncertain batch blocks execution')
            else:
                require(not any(p.name!='execution.lock' for p in self.campaign.iterdir()),'Campaign ledger missing from existing results')
                self.state=dict(schema_version='2.0',campaign_id=CAMPAIGN_ID,campaign_hash=self.frozen.campaign_hash,harness_hash=core.harness_hash(),jobs={},batches={},github_gets=0,halted=False,last_dispatch_at=None)
                self.check()
            yield self
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def begin_run(self):
        self.check()
        require(not self.state['halted'] and all(b['status']=='completed' or bid in self._closed_batches for bid,b in self.state['batches'].items()),'Prior incomplete batch blocks execution')
        require(self.frozen.batch_id not in self.state['batches'],'Selected batch already claimed; no replay')
        require(not self.directory.exists(),'Unregistered batch artifacts exist')
        self.state['batches'][self.frozen.batch_id]=dict(status='started',authorization_hash=self.auth.hash,manifest_hash=self.frozen.manifest_hash,case_ids=list(self.frozen.case_ids),maximum_usd=str(self.auth.maximum),holds={p:str(v) for p,v in self.auth.holds.items()},github_gets=0)
        self.check();self.save()  # Crash here blocks replay even before directory creation.
        self.directory.parent.mkdir(mode=0o700,exist_ok=True)
        require(not self.directory.parent.is_symlink() and self.directory.parent.stat().st_mode & 0o077==0)
        self.directory.mkdir(mode=0o700)
    def current_jobs(self):
        return {k:j for k,j in self.state['jobs'].items() if j['batch_id']==self.frozen.batch_id}
    def current_github_gets(self):
        return self.state['batches'][self.frozen.batch_id]['github_gets']
    def check(self):
        self._check_accounting()
        from .recovery import verified_closures
        self._closed_batches=verified_closures(self.campaign,self.frozen,self.state)
        require(self.state['harness_hash']==core.harness_hash() or bool(self._closed_batches),'Campaign executable drift without approved transition')
    def _check_accounting(self):
        s=self.state
        require(set(s)=={'schema_version','campaign_id','campaign_hash','harness_hash','jobs','batches','github_gets','halted','last_dispatch_at'})
        require(s['schema_version']=='2.0' and s['campaign_id']==CAMPAIGN_ID and s['campaign_hash']==self.frozen.campaign_hash,'Campaign configuration drift')
        require(type(s['halted']) is bool and isinstance(s['jobs'],dict) and isinstance(s['batches'],dict))
        require(set(s['batches'])<=set(BATCH_IDS) and type(s['github_gets']) is int and 0<=s['github_gets']<=24)
        declared=Decimal(0);held=Decimal(0);scans=0;ai=0;static=0
        definitions={b['batch_id']:b['case_ids'] for b in self.frozen.plan['batches']}
        for bid,b in s['batches'].items():
            require(set(b)=={'status','authorization_hash','manifest_hash','case_ids','maximum_usd','holds','github_gets'})
            require(b['status'] in ['started','completed'] and b['case_ids']==definitions[bid])
            require(isinstance(b['authorization_hash'],str) and len(b['authorization_hash'])==64 and isinstance(b['manifest_hash'],str) and len(b['manifest_hash'])==64)
            ceiling=money(b['maximum_usd']);require(0<ceiling<=money('0.10'))
            require(set(b['holds'])==set(PROVIDERS) and all(money(v)>0 for v in b['holds'].values()))
            require(sum(money(v) for v in b['holds'].values())*2<=ceiling)
            require(type(b['github_gets']) is int and 0<=b['github_gets']<=4)
            declared+=ceiling;totals={p:0 for p in ANALYZERS};batch_held=Decimal(0);batch_scans=0
            jobs=[(k,j) for k,j in s['jobs'].items() if j.get('batch_id')==bid]
            for key,j in jobs:
                require(set(j)=={'case_id','analyzer','batch_id','status','provider_attempts','scan_attempts','held_usd','reserved_at'})
                require(j['case_id'] in definitions[bid] and j['analyzer'] in ANALYZERS and key==j['case_id']+'--'+j['analyzer'],'Cross-batch case or duplicate identity mismatch')
                require(j['status'] in ['reserved','dispatching','completed','failed','unknown_outcome'])
                require(type(j['provider_attempts']) is int and j['provider_attempts'] in [0,1] and type(j['scan_attempts']) is int and 0<=j['scan_attempts']<=2)
                is_ai=j['analyzer'] in PROVIDERS
                require(j['scan_attempts']==0 if is_ai else j['provider_attempts']==0)
                require(money(j['held_usd'])==(money(b['holds'][j['analyzer']]) if is_ai else Decimal(0)))
                if j['status']=='completed':require(j['provider_attempts']==1 if is_ai else j['scan_attempts']==2)
                totals[j['analyzer']]+=1;batch_held+=money(j['held_usd']);batch_scans+=j['scan_attempts']
                ai+=int(is_ai);static+=int(not is_ai)
            require(all(n<=2 for n in totals.values()) and batch_held<=ceiling and batch_scans<=4,'Batch count or spend cap exceeded')
            if b['status']=='completed':require(len(jobs)==8 and b['github_gets']==4 and all(j['status']=='completed' for k,j in jobs),'Completed batch evidence incomplete')
            held+=batch_held;scans+=batch_scans
        require(all(j.get('batch_id') in s['batches'] for j in s['jobs'].values()))
        require(ai<=36 and static<=12 and scans<=24 and held<=declared<=money('0.60'),'Campaign count or financial ceiling exhausted')
        require(s['github_gets']==sum(b['github_gets'] for b in s['batches'].values()))
    def _active(self,allow_halted=False):
        self.check()
        batch=self.state['batches'].get(self.frozen.batch_id)
        require(self.frozen.batch_id not in self._closed_batches and batch and batch['status']=='started' and (not self.state['halted'] or allow_halted),'Closed/inactive batch cannot resume')
        require(batch['authorization_hash']==self.auth.hash and batch['manifest_hash']==self.frozen.manifest_hash,'Active authorization mismatch')
    def save(self):
        self.check()
        super().save()
    def reserve(self,cid,provider):
        self._active()
        require(cid in self.frozen.case_ids and provider in ANALYZERS and not self.state['halted'],'Unauthorized batch case/provider')
        b=self.state['batches'].get(self.frozen.batch_id)
        require(b and b['status']=='started' and b['authorization_hash']==self.auth.hash and b['manifest_hash']==self.frozen.manifest_hash,'Active batch authorization mismatch')
        key=cid+'--'+provider;require(key not in self.state['jobs'],'Globally consumed case/provider attempt')
        self.state['jobs'][key]=dict(case_id=cid,analyzer=provider,batch_id=self.frozen.batch_id,status='reserved',provider_attempts=0,scan_attempts=0,held_usd=str(self.auth.holds.get(provider,Decimal(0))),reserved_at=utc())
        self.check();self.save();return key
    def dispatch(self,key,scanner=False):
        self._active()
        require(self.state['jobs'][key]['batch_id']==self.frozen.batch_id and not self.state['halted'],'Dispatch outside selected batch')
        super().dispatch(key,scanner)
    def github(self):
        self._active()
        b=self.state['batches'][self.frozen.batch_id]
        require(b['github_gets']<4 and self.state['github_gets']<24)
        b['github_gets']+=1;self.state['github_gets']+=1;self.check();self.save()
    def finish(self,key,success):
        self._active(allow_halted=not success)
        require(self.state['jobs'][key]['batch_id']==self.frozen.batch_id)
        super().finish(key,success)
    def complete_run(self):
        self._active()
        self.state['batches'][self.frozen.batch_id]['status']='completed'
        self.check();self.save()


from .runner import Runner

class BatchRunner(Runner):
    """Reuse the same service/transport execution path with the campaign journal."""
    def __init__(self,frozen,auth,run_id,**kwargs):
        require(frozen.batch_id==auth.data['batch_id'])
        super().__init__(frozen,auth,CAMPAIGN_DIRECTORY,run_id,ledger=CampaignLedger(auth,frozen),**kwargs)
