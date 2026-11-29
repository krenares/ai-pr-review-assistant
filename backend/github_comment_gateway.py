"""Bounded public GitHub snapshots and individual comments; no reviews or retries."""
import hashlib
import json
import re
from urllib.parse import urlsplit
from pathlib import PurePosixPath
import httpx
from review_common import SENSITIVE_CONTENT
from github_service import MAX_FILES, PAGE_SIZE, MAX_PATCH_CHARACTERS, MAX_TOTAL_PATCH_CHARACTERS

API_VERSION = '2026-03-10'
HUNK = re.compile(r'^@@ -([0-9]{1,10})(?:,([0-9]{1,10}))? \+([0-9]{1,10})(?:,([0-9]{1,10}))? @@(?:.*)$')

class CommentError(Exception):
    def __init__(self, status, message):self.status=status;self.message=message;super().__init__(message)

def demand(value, message='GitHub comment data could not be verified.', status=409):
    if not value:raise CommentError(status,message)

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def sha(value):return hashlib.sha256(value).hexdigest()
def safe_path(path):
    return isinstance(path,str) and 0<len(path)<=512 and not path.startswith('/') and '..' not in PurePosixPath(path).parts and str(PurePosixPath(path))==path and not re.search(r'[\x00-\x1f\x7f\\]',path)

def changed_locations(path, patch, head):
    """Require complete, ordered hunks. Return changed lines only, never guesses."""
    if not safe_path(path) or not isinstance(patch,str) or len(patch)>MAX_PATCH_CHARACTERS:return []
    result=[];active=None;old_end=new_end=0;seen=set()
    def finish():return active is not None and active['old_used']==active['old_count'] and active['new_used']==active['new_count']
    for raw in patch.splitlines():
        h=HUNK.fullmatch(raw)
        if h:
            if active is not None and not finish():return []
            old=int(h[1]);new=int(h[3]);oc=int(h[2]) if h[2] is not None else 1;nc=int(h[4]) if h[4] is not None else 1
            if old<old_end or new<new_end or max(old,new,oc,nc)>2147483647:return []
            active=dict(old=old,new=new,old_count=oc,new_count=nc,old_used=0,new_used=0)
            old_end=old+oc;new_end=new+nc
            continue
        if active is None:return []
        if raw=='\\ No newline at end of file':continue
        if not raw or raw[0] not in ' +-':return []
        prefix=raw[0];line=active['old'] if prefix=='-' else active['new'];side='LEFT' if prefix=='-' else 'RIGHT'
        if prefix in '+-':
            if line<=0 or (side,line) in seen:return []
            seen.add((side,line))
            # Never send a credential-like source literal to the browser.
            if not SENSITIVE_CONTENT.search(raw):
                result.append(dict(id=sha(canonical([head,path,side,line,sha(patch.encode())])),path=path,line=line,side=side,text=raw[1:161]))
        if prefix in ' -':active['old']+=1;active['old_used']+=1
        if prefix in ' +':active['new']+=1;active['new_used']+=1
        if active['old_used']>active['old_count'] or active['new_used']>active['new_count']:return []
    return result if finish() else []

class CommentGitHub:
    def __init__(self,token=None,transport=None):self.token=token;self.transport=transport
    async def request(self,method,path,body=None):
        demand(method in {'GET','POST'} and path.startswith('/repos/'),'Unsupported GitHub comment operation.',400)
        headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':API_VERSION,'User-Agent':'capstone-review-comments'}
        if self.token:headers['Authorization']='Bearer '+self.token
        try:
            async with httpx.AsyncClient(base_url='https://api.github.com',headers=headers,timeout=10,follow_redirects=False,trust_env=False,transport=self.transport or httpx.AsyncHTTPTransport(retries=0)) as client:
                async with client.stream(method,path,json=body) as response:
                    data=bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        demand(len(data)<=2_000_000,'GitHub response exceeded the safe limit.',502)
                    if response.status_code!=(200 if method=='GET' else 201):
                        status=429 if response.status_code==429 or response.headers.get('x-ratelimit-remaining')=='0' else 403 if response.status_code in (401,403) else 404 if response.status_code==404 else 502
                        raise CommentError(status,'GitHub request failed. No automatic retry was made; inspect GitHub before any manual action.')
                    try:return json.loads(data),response.headers
                    except (ValueError,UnicodeError):raise CommentError(502,'GitHub returned invalid data. No automatic retry was made.') from None
        except (httpx.HTTPError,TimeoutError):raise CommentError(502,'GitHub request failed or timed out. Delivery may be uncertain; no automatic retry was made.') from None
    async def metadata(self,repo,number):
        repository,_=await self.request('GET',f'/repos/{repo}')
        pr,_=await self.request('GET',f'/repos/{repo}/pulls/{number}')
        try:
            demand(repository['full_name'].lower()==repo and repository['private'] is False and repository.get('archived') is False,'Only active public target repositories are supported.',403)
            demand(pr['base']['repo']['full_name'].lower()==repo and type(pr['number']) is int and pr['number']==number,'Repository or PR identity changed.')
            demand(pr['state']=='open' and pr.get('merged') is False,'The pull request is closed or merged.')
            head=pr['head']['sha'];base=pr['base']['sha'];demand(re.fullmatch('[0-9a-f]{40}',head) and re.fullmatch('[0-9a-f]{40}',base))
            demand(type(pr['changed_files']) is int and 0<=pr['changed_files']<=MAX_FILES,'The PR exceeds the safe changed-file limit.')
            demand(isinstance(repository.get('permissions',{}),dict),'Repository permissions metadata is invalid.',502)
            return dict(repository=repo,pr_number=number,head_sha=head,base_sha=base,changed_files=pr['changed_files'],permissions=repository.get('permissions',{}))
        except (KeyError,TypeError,AttributeError):raise CommentError(502,'GitHub target metadata is incomplete.') from None
    async def snapshot(self,repo,number):
        target=await self.metadata(repo,number);files=[];locations=[];warnings=[];total=0;seen=set()
        for page in range(1,MAX_FILES//PAGE_SIZE+1):
            if len(files)>=target['changed_files']:break
            batch,_=await self.request('GET',f'/repos/{repo}/pulls/{number}/files?per_page={PAGE_SIZE}&page={page}')
            demand(isinstance(batch,list) and len(batch)<=PAGE_SIZE,'GitHub changed-file data is incomplete.',502)
            for f in batch:
                demand(isinstance(f,dict) and safe_path(f.get('filename')) and f['filename'] not in seen,'GitHub changed-file paths are invalid or duplicated.',502)
                seen.add(f['filename']);previous=f.get('previous_filename')
                demand(previous is None or safe_path(previous),'GitHub rename metadata is invalid.',502)
                patch=f.get('patch');total+=len(patch) if isinstance(patch,str) else 0
                demand(total<=MAX_TOTAL_PATCH_CHARACTERS,'Current diff exceeds the safe preview limit.')
                options=changed_locations(f['filename'],patch,target['head_sha'])
                if len(locations)+len(options)>1000:options=[]
                if not options:warnings.append('Some files have no complete, safely displayable changed-line targets; use general comments.')
                files.append(dict(path=f['filename'],previous_path=previous,patch_sha256=sha(patch.encode()) if isinstance(patch,str) else None))
                locations.extend(options)
            if len(batch)<PAGE_SIZE:break
        demand(len(files)==target['changed_files'],'Changed-file retrieval is incomplete. Refresh later.')
        after=await self.metadata(repo,number);self.same(target,after)
        return {**target,'files':files,'locations':locations,'warnings':list(dict.fromkeys(warnings))}
    @staticmethod
    def same(before,after):
        demand(all(before[k]==after[k] for k in ('repository','pr_number','head_sha','base_sha','changed_files')),'PR revisions changed. Discard the preview and prepare again.')
    async def existing_comments(self,repo,number):
        comments=[]
        for kind in ('pulls','issues'):
            for page in range(1,4):
                data,headers=await self.request('GET',f'/repos/{repo}/{kind}/{number}/comments?per_page=100&page={page}')
                demand(isinstance(data,list) and len(data)<=100 and all(isinstance(c,dict) and isinstance(c.get('body'),str) for c in data),'GitHub duplicate-comment data is incomplete.',502)
                comments.extend(data)
                if 'rel="next"' not in headers.get('link',''):break
                demand(page<3,'Too many existing comments to verify duplicates safely.')
        return comments
    async def post_comment(self,target,comment):
        repo=target['repository'];number=target['pr_number'];location=comment['location']
        path=f'/repos/{repo}/issues/{number}/comments';body={'body':comment['body']}
        if location:
            path=f'/repos/{repo}/pulls/{number}/comments';body.update(commit_id=target['head_sha'],path=location['path'],line=location['line'],side=location['side'])
        value,_=await self.request('POST',path,body)
        demand(isinstance(value,dict) and type(value.get('id')) is int and value['id']>0 and value.get('body')==comment['body'],'GitHub did not confirm the exact comment; delivery is uncertain.',502)
        link=value.get('html_url')
        demand(isinstance(link,str),'GitHub did not confirm the target comment URL; delivery is uncertain.',502)
        parsed=urlsplit(link)
        demand(parsed.scheme=='https' and parsed.netloc=='github.com' and parsed.path.lower() in (f'/{repo}/pull/{number}',f'/{repo}/issues/{number}') and not parsed.query and bool(parsed.fragment),'GitHub returned an unverified comment target; delivery is uncertain.',502)
        if location:
            demand(value.get('commit_id')==target['head_sha'] and value.get('path')==location['path'] and type(value.get('line')) is int and value.get('line')==location['line'] and value.get('side')==location['side'],'GitHub did not confirm the exact inline location; delivery is uncertain.',502)
        return value['id']
