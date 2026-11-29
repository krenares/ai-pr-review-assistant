"""Saved findings -> editable previews -> explicitly confirmed individual comments.
No AI calls, database writes, review submission, approval or merge operations.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
import asyncio
import fcntl
import json
import os
import re
import secrets
import threading
import time
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from github_service import Settings, parse_pull_request_url
from github_comment_gateway import CommentGitHub, CommentError, demand, canonical, sha, safe_path
from review_common import SENSITIVE_CONTENT

ORIGINS={'http://127.0.0.1:5173','http://localhost:5173'}
LEDGER=Path(__file__).resolve().parent/'.local/github-comment-publications'
MARKER='<!-- capstone-finding:'

class Selection(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    finding_id:str=Field(pattern=r'^[0-9a-f-]{36}$')
    body:str=Field(min_length=1,max_length=6000)
    location_id:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    location_confirmed:bool=False
class PreviewInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    draft_id:str=Field(pattern=r'^[0-9a-f]{32}$')
    selections:list[Selection]=Field(min_length=1,max_length=5)
class PublishInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    preview_id:str=Field(pattern=r'^[0-9a-f]{32}$')
    confirmation:str=Field(max_length=300)
    acknowledged:bool

@dataclass(frozen=True)
class PublicationSettings:
    enabled:bool=False
    token:str|None=field(default=None,repr=False)
    write_permission_confirmed:bool=False
    repositories:tuple=()
    @classmethod
    def current(cls):
        return cls(os.getenv('GITHUB_COMMENT_PUBLICATION_ENABLED','false').lower()=='true',os.getenv('GITHUB_COMMENT_TOKEN') or None,os.getenv('GITHUB_COMMENT_TOKEN_WRITE_CONFIRMED','false').lower()=='true',tuple(x.strip().lower() for x in os.getenv('GITHUB_COMMENT_REPOSITORIES','').split(',') if x.strip()))
    def reason(self,repo):
        if not self.enabled:return 'GitHub publication is disabled. Preview, editing and copying remain available.'
        if not self.token or not self.token.startswith(('github_pat_', 'ghs_', 'ghu_')) or not self.write_permission_confirmed:return 'A dedicated repository-scoped Pull requests: write token and operator permission confirmation are required.'
        if repo not in self.repositories:return 'This repository is not allowlisted for publication.'
        return None

class PublicationLedger:
    """Create-only consumed claims, including failures/uncertain delivery. No replay."""
    def __init__(self,path=LEDGER):self.path=Path(path)
    def private(self,path,directory=False):
        demand(not path.is_symlink() and path.stat().st_uid==os.getuid() and path.stat().st_mode&0o077==0,'Publication ledger permissions are unsafe.',503)
        demand(path.is_dir() if directory else path.is_file(),'Publication ledger is invalid.',503)
    def sync_directory(self,path):
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    @contextmanager
    def locked(self):
        if not self.path.parent.exists():
            self.path.parent.mkdir(mode=0o700);self.sync_directory(self.path.parent.parent)
        self.private(self.path.parent,True)
        if not self.path.exists():
            self.path.mkdir(mode=0o700);self.sync_directory(self.path.parent)
        self.private(self.path,True)
        fd=os.open(self.path/'.publish.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            self.private(self.path/'.publish.lock')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise CommentError(409,'Another publication is active. No request was sent.') from None
            yield self
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def publish(self,name,payload):
        self.private(self.path,True);tmp=self.path/('.pending-'+secrets.token_hex(16));record={'payload':payload,'sha256':sha(canonical(payload))}
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(canonical(record));f.flush();os.fsync(f.fileno())
        os.link(tmp,self.path/name,follow_symlinks=False);self.sync_directory(self.path);tmp.unlink();self.sync_directory(self.path)
    def consumed(self):
        files=list(self.path.iterdir());demand(len(files)<=512,'Publication audit limit reached; manual review is required.',503)
        claims={};results=[];keys=set()
        for path in files:
            if path.name=='.publish.lock':continue
            demand(re.fullmatch(r'(claim|result)-[0-9a-f]{32}\.json',path.name) is not None,'Publication ledger has interrupted or unexpected files. Do not retry.',503)
            self.private(path);demand(path.stat().st_size<=64000,'Publication ledger is invalid.',503)
            try:
                value=json.loads(path.read_text());payload=value['payload'];demand(set(value)=={'payload','sha256'} and value['sha256']==sha(canonical(payload)))
                batch=payload['batch_id'];demand(path.name.endswith(batch+'.json'))
                if path.name.startswith('claim-'):
                    demand(payload['kind']=='claim' and 1<=len(payload['entries'])<=5)
                    for entry in payload['entries']:
                        demand(set(entry)=={'key','body_sha256'} and all(re.fullmatch('[0-9a-f]{64}',v) for v in entry.values()))
                        demand(entry['key'] not in keys,'Duplicate durable claim; manual review required.',503);keys.add(entry['key'])
                    claims[batch]=payload
                else:results.append(payload)
            except (KeyError,ValueError,TypeError):raise CommentError(503,'Publication ledger is malformed. Do not retry.') from None
        demand(all(v.get('kind')=='result' and v.get('batch_id') in claims for v in results),'Publication claim evidence is missing.',503)
        return keys


def finding_key(repo,number,finding_id):return sha(canonical([repo,number,finding_id]))
def marker(finding_id):return MARKER+finding_id+' -->'
def validate_body(body):
    demand(isinstance(body,str) and 0<len(body.strip())<=6000 and len(body.encode())<=24000,'Enter a comment body up to 6,000 characters.',422)
    demand(not SENSITIVE_CONTENT.search(body) and MARKER not in body,'Credential-like text or reserved tracking markers cannot be included.',422)
    return body.strip()
def suggestion(review,finding):
    demand(safe_path(finding.file_path),'The saved finding path is invalid.',422)
    body=f'**[{finding.severity} · {finding.category}] {finding.title}**\n\n{finding.explanation}\n\n**Recommended fix:** {finding.recommendation}\n\nSaved finding file: `{finding.file_path}`.\n\n_AI-assisted suggestion from {review.provider} / {review.model_identifier}. The original reviewed revision is unknown; verify applicability before applying._'
    return validate_body(body)

class CommentService:
    def __init__(self,gateway_factory=CommentGitHub,settings=PublicationSettings.current,ledger=None,clock=time.monotonic):
        self.gateway_factory=gateway_factory;self.settings=settings;self.ledger=ledger or PublicationLedger();self.clock=clock;self.drafts={};self.previews={};self.cache_lock=threading.Lock();self.publish_lock=asyncio.Lock()
    def cache_put(self,cache,value,seconds):
        with self.cache_lock:
            for key in list(cache):
                if cache[key]['until']<=self.clock():del cache[key]
            demand(len(cache)<32,'Too many comment previews. Wait for older drafts to expire.',429)
            key=secrets.token_hex(16);cache[key]={**value,'until':self.clock()+seconds};return key
    def cache_get(self,cache,key,review_id):
        with self.cache_lock:
            value=cache.get(key)
            demand(value is not None and value['until']>self.clock() and value['review_id']==str(review_id),'This comment draft expired or belongs to another review. Prepare again.')
            return value
    def read_gateway(self):return self.gateway_factory(Settings.from_environment().token)
    async def prepare(self,review):
        demand(review.status=='completed','Only completed saved reviews can prepare comments.')
        try:owner,name,number=parse_pull_request_url(review.pr_url)
        except ValueError:raise CommentError(422,'Saved review PR identity is invalid.') from None
        repo=(owner+'/'+name).lower()
        demand(repo==(review.repository_owner+'/'+review.repository_name).lower() and number==review.pr_number,'Saved review target identity is inconsistent.')
        demand(len(review.findings)<=20,'This saved review exceeds the comment preparation limit.',413)
        entries=[];excluded=0
        for f in review.findings:
            try:body=suggestion(review,f)
            except CommentError:excluded+=1;continue
            entries.append(dict(finding_id=str(f.id),body=body,file_path=f.file_path,historical_line=f.line_number,eligible_location_ids=[]))
        config=self.settings();reason=config.reason(repo)
        base=dict(repository=repo,pr_number=number,review_id=str(review.id),original_revision='unknown',publication_enabled=reason is None,publication_reason=reason,excluded_count=excluded)
        if not entries:return {**base,'draft_id':None,'head_sha':None,'base_sha':None,'entries':[],'locations':[],'warnings':['No safe saved findings are available. No GitHub request was made.'],'expires_at':None}
        target=await self.read_gateway().snapshot(repo,number)
        for entry in entries:
            allowed={f['path'] for f in target['files'] if entry['file_path'] in (f['path'],f['previous_path'])}
            entry['eligible_location_ids']=[loc['id'] for loc in target['locations'] if loc['path'] in allowed]
        draft=self.cache_put(self.drafts,dict(review_id=str(review.id),target=target,entries={e['finding_id']:e for e in entries}),900)
        return {**base,'draft_id':draft,'head_sha':target['head_sha'],'base_sha':target['base_sha'],'entries':entries,'locations':target['locations'],'warnings':['Original AI review revisions were not stored. All findings start as general comments; selecting a current line requires your verification.',*target['warnings']],'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()}
    def selected(self,draft,selections):
        target=draft['target'];seen=set();comments=[];locations={v['id']:v for v in target['locations']}
        for item in selections:
            demand(item.finding_id in draft['entries'] and item.finding_id not in seen,'Unknown or duplicate finding selection.',422);seen.add(item.finding_id)
            entry=draft['entries'][item.finding_id];body=validate_body(item.body);location=None
            if item.location_id is not None:
                demand(item.location_confirmed is True and item.location_id in entry['eligible_location_ids'] and item.location_id in locations,'Verify an eligible current changed line, or use a general comment.',422)
                location={k:locations[item.location_id][k] for k in ('path','line','side')}
            comments.append(dict(finding_id=item.finding_id,body=body+f'\n\n_Target commit: {target["head_sha"]}._\n\n'+marker(item.finding_id),location=location,key=finding_key(target['repository'],target['pr_number'],item.finding_id)))
        return comments
    def check_duplicates(self,comments,existing):
        for comment in comments:
            text=comment['body'].split('\n\n_Target commit:')[0].strip()
            demand(not any(marker(comment['finding_id']) in c['body'] or c['body'].strip()==comment['body'].strip() or c['body'].split('\n\n_Target commit:')[0].strip()==text for c in existing),'A matching GitHub comment already exists. No duplicate will be posted.')
    async def preview(self,review_id,payload):
        draft=self.cache_get(self.drafts,payload.draft_id,review_id);comments=self.selected(draft,payload.selections)
        gateway=self.read_gateway();fresh=await gateway.snapshot(draft['target']['repository'],draft['target']['pr_number']);gateway.same(draft['target'],fresh)
        demand(fresh['files']==draft['target']['files'] and fresh['locations']==draft['target']['locations'],'The current diff changed. Prepare again.')
        self.check_duplicates(comments,await gateway.existing_comments(fresh['repository'],fresh['pr_number']))
        token=secrets.token_hex(32);phrase=f'Post {len(comments)} '+('comment' if len(comments)==1 else 'comments')+f' to {fresh["repository"]}#{fresh["pr_number"]} at {fresh["head_sha"]}'
        key=self.cache_put(self.previews,dict(review_id=str(review_id),target=fresh,comments=comments,token=token,phrase=phrase,used=False),300)
        reason=self.settings().reason(fresh['repository'])
        return dict(preview_id=key,repository=fresh['repository'],pr_number=fresh['pr_number'],head_sha=fresh['head_sha'],comments=[{k:v for k,v in c.items() if k!='key'} for c in comments],confirmation_token=token,confirmation_phrase=phrase,publication_enabled=reason is None,publication_reason=reason,expires_at=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    async def publish(self,review_id,payload,origin,token):
        preview=self.cache_get(self.previews,payload.preview_id,review_id);target=preview['target'];config=self.settings()
        demand(config.reason(target['repository']) is None,config.reason(target['repository']) or 'Publication is disabled.',403)
        demand(origin in ORIGINS and isinstance(token,str) and re.fullmatch('[0-9a-f]{64}',token) is not None and secrets.compare_digest(token,preview['token']) and payload.acknowledged is True and payload.confirmation==preview['phrase'],'Explicit confirmation from the local application is required.',403)
        demand(not self.publish_lock.locked(),'Another comment publication is active.',409)
        async with self.publish_lock:
            demand(not preview['used'],'This preview has already been consumed. Do not retry.')
            gateway=self.gateway_factory(config.token)
            with self.ledger.locked():
                consumed=self.ledger.consumed();demand(all(c['key'] not in consumed for c in preview['comments']),'These findings have already been attempted. Inspect GitHub; do not retry.')
                fresh=await gateway.snapshot(target['repository'],target['pr_number']);gateway.same(target,fresh)
                demand(fresh['files']==target['files'] and fresh['locations']==target['locations'],'Current diff verification failed.')
                demand(any(fresh['permissions'].get(p) is True for p in ('push','maintain','admin')),'Repository write-role permissions could not be verified.',403)
                self.check_duplicates(preview['comments'],await gateway.existing_comments(target['repository'],target['pr_number']))
                preview['used']=True
                batch=payload.preview_id
                self.ledger.publish('claim-'+batch+'.json',dict(kind='claim',batch_id=batch,at=datetime.now(timezone.utc).isoformat(),entries=[{'key':c['key'],'body_sha256':sha(c['body'].encode())} for c in preview['comments']]))
                outcomes=[];status='completed';failure_stage=None;stage='pre_dispatch_checks'
                try:
                    for c in preview['comments']:
                        stage='pre_dispatch_checks'
                        demand(self.settings()==config,'Publication configuration changed. No further requests will be sent.')
                        demand(preview['until']>self.clock(),'Confirmation expired. No further requests will be sent.')
                        current=await gateway.metadata(target['repository'],target['pr_number'])
                        gateway.same(target,current)
                        demand(any(current['permissions'].get(p) is True for p in ('push','maintain','admin')),'Repository permissions changed.',403)
                        self.check_duplicates([c],await gateway.existing_comments(target['repository'],target['pr_number']))
                        stage='posting_comment'
                        comment_id=await gateway.post_comment(target,c)
                        outcomes.append(dict(finding_id=c['finding_id'],status='posted',github_comment_id=comment_id))
                        stage='post_write_revision_check'
                        gateway.same(target,await gateway.metadata(target['repository'],target['pr_number']))
                except (Exception,asyncio.CancelledError):
                    status='halted_delivery_may_be_uncertain';failure_stage=stage
                self.ledger.publish('result-'+batch+'.json',dict(kind='result',batch_id=batch,status=status,posted=outcomes,failure_stage=failure_stage))
                return dict(status=status,posted=outcomes,failure_stage=failure_stage,consumed=len(preview['comments']),unconfirmed=len(preview['comments'])-len(outcomes),message='No retry or automatic continuation. Inspect GitHub before any manual action.' if status!='completed' else 'Selected comments were posted individually. No review was submitted or approved.')

_service=CommentService()
def get_comment_service():return _service
