"""Real adapters loaded ONLY behind explicit approval. No production flag enabling.
Uses immutable GitHub comparisons, existing SDK services and atomic persistence.
No evaluation modules, scanner imports, raw HTTP exception logging or retries.
"""
from contextlib import contextmanager
from pathlib import Path
import asyncio
import base64
import difflib
import json
import os
import re
import subprocess
import sys
from .core import ROOT, PRODUCTION_PLAN, require, digest, canonical, SafetyError

REPO='krenares/ai-pr-review-test-cases'
PREFIX={'openai':'OPENAI','claude':'ANTHROPIC','gemini':'GEMINI'}
STORED={'openai':'OpenAI','claude':'Anthropic','gemini':'Gemini'}

def native_usage(provider,body):
    u=body.get('usageMetadata' if provider=='gemini' else 'usage')
    require(isinstance(u,dict),'Missing provider usage',code='USAGE_UNAVAILABLE')
    def n(key,required=False):
        v=u.get(key);require(v is None and not required or type(v) is int and v>=0,'Invalid usage metadata',code='USAGE_INVALID');return v
    if provider=='gemini':
        i=n('promptTokenCount',True);response=n('candidatesTokenCount',True);thinking=n('thoughtsTokenCount');o=response+(thinking or 0);total=n('totalTokenCount',True)
        cache=n('cachedContentTokenCount');creation=None
        require(cache is None or cache<=i,'Inconsistent cached usage',code='USAGE_INCONSISTENT')
    elif provider=='claude':
        plain=n('input_tokens',True);cache=n('cache_read_input_tokens');creation=n('cache_creation_input_tokens');i=plain+(cache or 0)+(creation or 0)
        o=n('output_tokens',True);thinking=None;response=o;total=i+o
    else:
        i=n('input_tokens',True);o=n('output_tokens',True);total=n('total_tokens',True)
        thinking=(u.get('output_tokens_details') or {}).get('reasoning_tokens');cache=(u.get('input_tokens_details') or {}).get('cached_tokens');creation=None
        require(thinking is None or type(thinking) is int and 0<=thinking<=o,code='USAGE_INVALID')
        require(cache is None or type(cache) is int and 0<=cache<=i,code='USAGE_INVALID')
        response=o-thinking if thinking is not None else None
    require(total==i+o,'Inconsistent provider usage',code='USAGE_INCONSISTENT')
    return dict(input_tokens=i,output_tokens=o,total_tokens=total,thinking_tokens=thinking,response_tokens=response,cached_input_tokens=cache,cache_creation_input_tokens=creation)


def audited_transport(slot,payload,capture,delegate):
    import httpx2
    from review_common import INSTRUCTIONS,SENSITIVE_CONTENT
    def check(value,message='Safety check failed',*,code='TRANSPORT_PROFILE',stage='outgoing_validation'):
        if not value:
            error=SafetyError(message,code=code);error.failure_stage=stage
            raise error
    class Audited(httpx2.AsyncBaseTransport):
        def __init__(self):self.sent=False
        async def handle_async_request(self,request):
            check(not self.sent,'Second provider request prohibited',code='DUPLICATE_DISPATCH')
            self.sent=True  # Atomic event-loop entry claim before ANY await; never reset.
            raw=await request.aread();check(len(raw)<=10000,'Wire request input bound exceeded',code='TRANSPORT_LIMIT')
            data=json.loads(raw);p=slot['provider'];model=slot['model']
            check(request.method=='POST' and request.url.scheme=='https' and not request.url.query,code='TRANSPORT_DESTINATION')
            hosts={'openai':'api.openai.com','claude':'api.anthropic.com','gemini':'generativelanguage.googleapis.com'}
            check(request.url.host==hosts[p],code='TRANSPORT_DESTINATION')
            if p=='openai':
                check(request.url.path=='/v1/responses' and set(data)<={'input','instructions','max_output_tokens','model','reasoning','store','text'})
                check(data.get('model')==model,code='MODEL_IDENTITY')
                check(data.get('max_output_tokens')==3000 and data.get('store') is False)
                check(data.get('reasoning')==({'effort':'low'} if model=='gpt-6-luna' else None))
                check(len(data['input'])==1 and data['input'][0]['role']=='user')
                actual=data['input'][0]['content'];instruction=data['instructions'];schema=data.get('text',{}).get('format',{}).get('schema')
            elif p=='claude':
                check(request.url.path=='/v1/messages' and set(data)<={'model','max_tokens','messages','system','thinking','output_config'})
                check(data.get('model')==model,code='MODEL_IDENTITY')
                check(data.get('max_tokens')==3000 and data.get('thinking')=={'type':'disabled'})
                check(len(data['messages'])==1 and data['messages'][0]['role']=='user')
                actual=data['messages'][0]['content'];instruction=data['system'];schema=data.get('output_config',{}).get('format',{}).get('schema')
            else:
                check(request.url.path=='/v1beta/models/'+model+':generateContent' and set(data)<={'contents','generationConfig','systemInstruction'})
                c=data['generationConfig'];check(set(c)<={'maxOutputTokens','candidateCount','thinkingConfig','responseMimeType','responseJsonSchema'})
                check(c['maxOutputTokens']==3000 and c['candidateCount']==1 and c['thinkingConfig'] in [{'thinkingLevel':'LOW'},{'thinking_level':'LOW'}] and c['responseMimeType']=='application/json')
                check(len(data['contents'])==1 and len(data['contents'][0]['parts'])==1)
                actual=data['contents'][0]['parts'][0]['text'];instruction=''.join(p['text'] for p in data['systemInstruction']['parts']);schema=c.get('responseJsonSchema')
            check(actual==payload and digest(actual.encode())==slot['payload_sha256'] and instruction==INSTRUCTIONS,'Actual outgoing payload changed',code='TRANSPORT_PAYLOAD')
            check(isinstance(schema,dict) and set(schema.get('properties',{}))=={'summary','findings'})
            check(not SENSITIVE_CONTENT.search(actual),'Sensitive input blocked',code='TRANSPORT_PAYLOAD')
            capture('outgoing',{'body_sha256':digest(raw),'payload_sha256':digest(actual.encode()),'wire_bytes':len(raw)})
            response=await delegate.handle_async_request(request)
            body_raw=await response.aread();check(len(body_raw)<=2_000_000,'Provider response too large',code='TRANSPORT_LIMIT',stage='provider_observation')
            model_actual=None;usage=None;parse_failed=False;usage_failure='USAGE_UNAVAILABLE'
            try:
                body=json.loads(body_raw);model_actual=body.get('modelVersion' if p=='gemini' else 'model')
                if not isinstance(model_actual,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,100}',model_actual) or SENSITIVE_CONTENT.search(model_actual):model_actual=None
                usage=native_usage(p,body)
            except SafetyError as error:usage_failure=error.code
            except (ValueError,TypeError,KeyError):parse_failed=True
            capture('observed',{'http_status':response.status_code,'model':model_actual,'usage':usage})
            check(response.status_code==200,'Unexpected provider status',code='PROVIDER_HTTP',stage='provider_observation')
            check(not parse_failed,'Invalid response metadata',code='RESULT_SCHEMA',stage='provider_observation')
            check(model_actual in slot['returned_model_allowlist'],'Unexpected returned model',code='MODEL_IDENTITY',stage='provider_observation')
            check(usage is not None,'Usage unavailable',code=usage_failure,stage='provider_observation')
            return response
        async def aclose(self):await delegate.aclose()
    return Audited()


def github_environment():
    """Allowlist only OS/GitHub CLI settings, excluding AI/DB secrets and debug flags."""
    allowed={'PATH','HOME','TMPDIR','LANG','LC_ALL','LC_CTYPE','GH_TOKEN','GITHUB_TOKEN',
             'GH_CONFIG_DIR','SSL_CERT_FILE','SSL_CERT_DIR','CURL_CA_BUNDLE'}
    env={k:v for k,v in os.environ.items() if k in allowed}
    env.update(GH_PROMPT_DISABLED='1',GH_NO_UPDATE_NOTIFIER='1',NO_COLOR='1')
    return env


def assert_application_stopped():
    """Known listeners must be absent; arbitrary clients need operator attestation.
    This probes loopback only, does not stop services, and does not reserve ports.
    Unknown network errors fail closed rather than imply an absent listener.
    """
    import errno
    import socket
    for family,host in [(socket.AF_INET,'127.0.0.1'),(socket.AF_INET6,'::1')]:
        for port in (8000,5173):
            try:
                with socket.socket(family,socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.2);result=probe.connect_ex((host,port))
            except OSError as error:
                if family==socket.AF_INET6 and error.errno==errno.EAFNOSUPPORT:continue
                raise SafetyError('Application isolation cannot be verified',code='OPERATOR_ISOLATION') from None
            require(result==errno.ECONNREFUSED,'Normal API and Vite must be stopped',code='OPERATOR_ISOLATION',stage='disabled_check')


class Runtime:
    def __init__(self,plan):
        from .campaigns import spec_for
        require(spec_for(plan.path) is not None,'Production campaign location is fixed; no copied-plan execution',code='INPUT_BINDING',stage='initialization')
        require(all(os.getenv(p+'_ANALYSIS_ENABLED','false').lower() in {'false','0','no','off'} for p in PREFIX.values()),'Inherited analysis flags must be disabled',code='PROVIDERS_NOT_DISABLED',stage='initialization')
        for prefix in PREFIX.values():os.environ.setdefault(prefix+'_ANALYSIS_ENABLED','false')
        sys.path.insert(0,str(ROOT/'backend'))
        from dotenv import load_dotenv
        load_dotenv(ROOT/'backend/.env',override=False)
        self.plan=plan;self.prepared={};self.settings={}
    def assert_exclusive(self):
        from .campaigns import spec_for
        spec=spec_for(self.plan.path)
        if spec and spec.predecessors:assert_application_stopped()
    async def ensure_disabled(self):
        import httpx
        require(all(os.getenv(p+'_ANALYSIS_ENABLED','false').lower() in {'false','0','no','off'} for p in PREFIX.values()),'Production flags must stay disabled',code='PROVIDERS_NOT_DISABLED',stage='disabled_check')
        from .campaigns import spec_for
        spec=spec_for(self.plan.path)
        if spec and spec.predecessors:
            self.assert_exclusive()
            return  # No normal HTTP worker is allowed; local flags remain disabled.
        async with httpx.AsyncClient(timeout=10,trust_env=False,follow_redirects=False) as c:
            response=await c.get('http://127.0.0.1:8000/api/analysis-readiness');require(response.status_code==200)
            d=response.json();require(d['generation_verified'] is False and len(d['providers'])==3 and all(p['enabled'] is False and p['can_initiate'] is False for p in d['providers']))
    @contextmanager
    def readonly(self):
        from sqlalchemy import text
        from sqlalchemy.orm import Session
        from database import get_engine,verify_database_target
        with get_engine().connect() as connection:
            tx=connection.begin();connection.execute(text('SET TRANSACTION READ ONLY'));verify_database_target(connection)
            s=Session(bind=connection)
            try:yield s
            finally:s.close();tx.rollback()
    async def check_ready(self,slot):
        from review_persistence_service import ReviewPersistenceService
        from openai_review_service import ReviewSettings
        from claude_review_service import ClaudeSettings
        from gemini_review_service import GeminiSettings
        from model_catalog import get_model_catalog,validate_model_choice
        validate_model_choice(slot['provider'],slot['model'])
        await get_model_catalog().resolve(slot['provider'],slot['model'],slot['model'])
        cls={'openai':ReviewSettings,'claude':ClaudeSettings,'gemini':GeminiSettings}[slot['provider']]
        configured=cls.from_environment();require(bool(configured.api_key.get_secret_value().strip()),'Credentials missing')
        # Explicit per-object opt-in ONLY within this already authorized runner. No env flag is enabled.
        self.settings[slot['request_id']]=cls(enabled=True,api_key=configured.api_key,model=slot['model'],max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0)
        await asyncio.to_thread(ReviewPersistenceService(self.readonly).check_ready,STORED[slot['provider']],require_model_identity=True)
    async def existing_review(self,slot):
        from sqlalchemy import select,func
        from models import Review
        def check():
            with self.readonly() as s:
                names=['Anthropic','Claude'] if slot['provider']=='claude' else [STORED[slot['provider']]]
                return s.scalar(select(Review.id).where(func.lower(Review.repository_owner)=='krenares',func.lower(Review.repository_name)=='ai-pr-review-test-cases',Review.pr_number==slot['pr_number'],Review.provider.in_(names)).limit(1)) is not None
        return await asyncio.to_thread(check)
    def gh(self,path):
        r=subprocess.run(['gh','api','--hostname','github.com','repos/'+REPO+'/'+path],capture_output=True,timeout=15,env=github_environment())
        require(r.returncode==0 and len(r.stdout)<=2_000_000,'GitHub verification unavailable')
        return json.loads(r.stdout)
    def pointers(self,slot):
        p=self.gh('pulls/'+str(slot['pr_number']));c=self.plan.cases[slot['pr_number']]
        require(p['state']=='open' and p['draft'] and not p['merged'] and p['changed_files']==1)
        require(p['base']['repo']['full_name']==REPO and p['head']['repo']['full_name']==REPO)
        require((p['base']['sha'],p['head']['sha'],p['base']['ref'],p['head']['ref'])==(slot['base_sha'],slot['head_sha'],c['base_branch'],c['head_branch']),'PR revision drift')
        return p
    async def recheck(self,slot):await asyncio.to_thread(self.pointers,slot)
    async def prepare(self,slot):return await asyncio.to_thread(self._prepare,slot)
    def _prepare(self,slot):
        from schemas import PullRequestResponse,ChangedFile
        from review_common import prepare_input,INSTRUCTIONS
        from review_schemas import ModelReview
        p=self.pointers(slot);case=self.plan.cases[slot['pr_number']]
        comparison=self.gh('compare/'+slot['base_sha']+'...'+slot['head_sha'])
        require(comparison['merge_base_commit']['sha']==case['merge_base_sha'] and comparison['ahead_by']==1 and len(comparison['files'])==1)
        f=comparison['files'][0];require(f['status']=='modified' and f['filename'].startswith('demos/'))
        sources={}
        for side,revision in [('baseline',slot['base_sha']),('head',slot['head_sha'])]:
            blob=self.gh('git/blobs/'+(comparison['files'][0]['sha'] if side=='head' else self.gh('contents/'+f['filename']+'?ref='+revision)['sha']))
            require(blob['encoding']=='base64');raw=base64.b64decode(blob['content']);require(digest(raw)==case[side+'_sha256'])
            sources[side]=raw.decode('utf-8')
        diff=''.join(difflib.unified_diff(sources['baseline'].splitlines(True),sources['head'].splitlines(True),fromfile=f['filename'],tofile=f['filename']))
        require(digest(diff.encode())==case['canonical_diff_sha256'])
        patch=f.get('patch');require(isinstance(patch,str) and digest(patch.encode())==slot['patch_sha256'])
        pr=PullRequestResponse(repository=REPO,number=slot['pr_number'],title=p['title'],description=None,author=p['user']['login'],state='open',source_branch=case['head_branch'],target_branch=case['base_branch'],changed_files=1,additions=f['additions'],deletions=f['deletions'],files=[ChangedFile(filename=f['filename'],status='modified',additions=f['additions'],deletions=f['deletions'],patch=patch,patch_status='available')],files_omitted=0,incomplete=False,warnings=[])
        selected,coverage=prepare_input(pr,self.settings[slot['request_id']]);require(not coverage.partial)
        payload=json.dumps({'repository':REPO,'number':pr.number,'files':selected},ensure_ascii=False)
        basis=len(payload.encode())+len(INSTRUCTIONS.encode())+len(json.dumps(ModelReview.model_json_schema()).encode())+1024
        self.pointers(slot)
        self.prepared[slot['request_id']]=(pr,payload)
        result = {**{k:case[k] for k in ['base_sha','head_sha','merge_base_sha','baseline_sha256','head_sha256','canonical_diff_sha256']},'payload_sha256':digest(payload.encode()),'patch_sha256':digest(patch.encode()),'diff_characters':len(patch),'files':1,'partial':False,'input_byte_basis':basis}
        from .result_policy import enabled
        if enabled(self.plan):
            from review_common import changed_line_positions
            result['result_binding']={'file_path':f['filename'],'patch_sha256':digest(patch.encode()),'changed_patch_positions':sorted(changed_line_positions(selected[0]['patch']))}
        return result
    async def generate(self,slot,capture):
        import httpx2
        from openai_review_service import OpenAIReviewService
        from claude_review_service import ClaudeReviewService
        from gemini_review_service import GeminiReviewService
        pr,payload=self.prepared[slot['request_id']]
        transport=audited_transport(slot,payload,capture,httpx2.AsyncHTTPTransport(retries=0))
        cls={'openai':OpenAIReviewService,'claude':ClaudeReviewService,'gemini':GeminiReviewService}[slot['provider']]
        result=await cls(self.settings[slot['request_id']],transport=transport).analyze(pr.model_copy(deep=True))
        return result.model_dump(mode='json')
    async def persist(self,slot,analysis):
        from review_schemas import AnalysisResponse
        from review_persistence_service import ReviewPersistenceService
        pr,_=self.prepared[slot['request_id']]
        return await asyncio.to_thread(ReviewPersistenceService().save,slot['url'],pr,AnalysisResponse.model_validate(analysis),provider=STORED[slot['provider']],requested_model_identifier=slot['model'])
    async def verify_saved(self,slot,analysis,review_id):
        from uuid import UUID
        from review_persistence_service import ReviewPersistenceService,source_line_number
        saved=await asyncio.to_thread(ReviewPersistenceService(self.readonly).get,UUID(review_id))
        pr,_=self.prepared[slot['request_id']]
        if saved is None:return False
        if (saved.repository_owner.lower(),saved.repository_name.lower(),saved.pr_number,saved.provider,saved.requested_model_identifier,saved.model_identifier,saved.summary)!=( 'krenares','ai-pr-review-test-cases',slot['pr_number'],STORED[slot['provider']],slot['model'],analysis['model'],analysis['summary']):return False
        order=lambda row:row[:-1]+(row[-1] is None,row[-1] or 0)
        expected=sorted(((f['file_path'],f['severity'],f['category'],f['title'],f['explanation'],f['recommended_fix'],source_line_number(pr.files[0].patch,f['diff_line'])) for f in analysis['findings']),key=order)
        actual=sorted(((f.file_path,f.severity,f.category,f.title,f.explanation,f.recommendation,f.line_number) for f in saved.findings),key=order)
        return saved.id==UUID(review_id) and saved.input_tokens==analysis['usage']['input_tokens'] and saved.output_tokens==analysis['usage']['output_tokens'] and saved.files_analyzed==1 and saved.diff_characters_analyzed==slot['diff_characters'] and expected==actual and len(saved.reviewed_files)==1 and saved.reviewed_files[0].analyzed and saved.reviewed_files[0].file_path==pr.files[0].filename and saved.status=='completed' and saved.is_partial == analysis['coverage']['partial']
    async def close_disabled(self):
        # Never enable flags. Clearing per-object opt-in plus finally verification
        # avoids a crash leaving an enabled HTTP worker (none is launched).
        self.prepared.clear();self.settings.clear()
        for prefix in PREFIX.values():os.environ[prefix+'_ANALYSIS_ENABLED']='false'
        await self.ensure_disabled()
