"""Production service reuse with checked transports; no main/database imports."""
import asyncio
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import sys

from .core import ROOT, SafetyError, require, digest, canonical, PROVIDERS
sys.path.insert(0,str(ROOT/'backend'))
import httpx2
from review_common import INSTRUCTIONS, SENSITIVE_CONTENT, prepare_input
from review_schemas import ModelReview
from schemas import PullRequestResponse
from static_analyzer import SemgrepAnalyzer
from static_service import StaticAnalysisService
from static_source import SourceSnapshot
from static_schemas import StaticFileCoverage

SDK_PACKAGES={'OpenAI':'openai','Anthropic':'anthropic','Gemini':'google-genai'}
KEY_NAMES={'OpenAI':'OPENAI_API_KEY','Anthropic':'ANTHROPIC_API_KEY','Gemini':'GEMINI_API_KEY'}
HOSTS={'OpenAI':'api.openai.com','Anthropic':'api.anthropic.com','Gemini':'generativelanguage.googleapis.com'}

def sdk_versions():
    from importlib.metadata import distributions
    paths=list((ROOT/'backend/.tools/semgrep/lib').glob('python*/site-packages'))
    versions=[d.version for path in paths for d in distributions(path=[str(path)]) if d.metadata.get('Name','').lower()=='semgrep']
    require(versions==['1.185.0'],'Installed scanner version uncertain')
    return {**{p:version(p) for p in ['openai','anthropic','google-genai','httpx2']},'semgrep':versions[0],'python':sys.version.split()[0]}


def safe(value,key=''):
    rendered=json.dumps(value,ensure_ascii=False)
    require(not SENSITIVE_CONTENT.search(rendered) and not (key and key in rendered),'Sensitive output withheld')
    return value


def usage_from_native(provider,body):
    u=body.get('usageMetadata') if provider=='Gemini' else body.get('usage')
    require(isinstance(u,dict),'Usage unavailable; stop without retry')
    def number(name,required=False):
        n=u.get(name)
        require(n is None and not required or type(n) is int and n>=0,'Invalid/missing usage')
        return n
    extra={}
    if provider=='Gemini':
        i=number('promptTokenCount',True);response=number('candidatesTokenCount',True);thinking=number('thoughtsTokenCount');total=number('totalTokenCount',True)
        o=response+(thinking or 0);cached=number('cachedContentTokenCount');creation=None;includes=True
    elif provider=='Anthropic':
        plain=number('input_tokens',True);cached=number('cache_read_input_tokens');creation=number('cache_creation_input_tokens');i=plain+(cached or 0)+(creation or 0)
        o=number('output_tokens',True);response=o;thinking=None;total=i+o;includes=False
    else:
        i=number('input_tokens',True);o=number('output_tokens',True);total=number('total_tokens',True)
        details=u.get('output_tokens_details') or {};thinking=details.get('reasoning_tokens');cached=(u.get('input_tokens_details') or {}).get('cached_tokens');creation=None
        for n in [thinking,cached]:require(n is None or type(n) is int and n>=0,'Invalid usage breakdown')
        require(thinking is None or thinking<=o);response=o-thinking if thinking is not None else None;includes=True
    require(total==i+o,'Inconsistent usage totals')
    return dict(source='provider_response',input_tokens=i,output_tokens=o,response_tokens=response,thinking_tokens=thinking,total_tokens=total,cached_input_tokens=cached,cache_creation_input_tokens=creation,output_includes_thinking=includes,notes='Numeric provider usage only; cache/thinking aggregates are not double-counted. Conservative pricing uses maximum approved input/output rates.')


def extract(provider,body):
    if provider=='OpenAI':
        text=''.join(c.get('text','') for item in body.get('output',[]) for c in item.get('content',[]) if c.get('type')=='output_text')
        model=body.get('model')
    elif provider=='Anthropic':
        text=''.join(c.get('text','') for c in body.get('content',[]) if c.get('type')=='text');model=body.get('model')
    else:
        candidates=body.get('candidates') or []
        require(len(candidates)==1,'Invalid candidate count')
        text=''.join(c.get('text','') for c in candidates[0].get('content',{}).get('parts',[]) if not c.get('thought'))
        model=body.get('modelVersion')
    return ModelReview.model_validate_json(text).model_dump(),model


class CaptureTransport(httpx2.AsyncBaseTransport):
    def __init__(self,provider,case,auth,ledger,job,key,delegate):
        self.provider,self.case,self.auth,self.ledger,self.job,self.key,self.delegate=provider,case,auth,ledger,job,key,delegate
        self.evidence=None;self.raw_review=None;self.usage=None;self.returned_model=None;self.http_status=None;self.request_id=None
    async def handle_async_request(self,request):
        provider=self.provider;data=json.loads(await request.aread());model=self.auth.data['models'][provider]
        require(request.method=='POST' and request.url.scheme=='https' and request.url.host==HOSTS[provider],'Unexpected provider destination')
        if provider=='OpenAI':
            require(set(data)<={'input','instructions','max_output_tokens','model','reasoning','store','text'},'Unexpected request fields')
            require(request.url.path=='/v1/responses' and data.get('model')==model and data.get('max_output_tokens')==3000 and data.get('store') is False)
            require(data.get('reasoning')=={'effort':'low'})
            require(len(data.get('input',[]))==1 and data['input'][0].get('role')=='user')
            payload=data['input'][0]['content'];instruction=data.get('instructions');schema=data.get('text',{}).get('format',{}).get('schema')
        elif provider=='Anthropic':
            require(set(data)<={'model','max_tokens','messages','system','thinking','output_config'},'Unexpected request fields')
            require(request.url.path=='/v1/messages' and data.get('model')==model and data.get('max_tokens')==3000 and data.get('thinking')=={'type':'disabled'})
            require(len(data.get('messages',[]))==1 and data['messages'][0].get('role')=='user')
            payload=data['messages'][0]['content'];instruction=data.get('system');schema=data.get('output_config',{}).get('format',{}).get('schema')
        else:
            require(set(data)<={'contents','generationConfig','systemInstruction'},'Unexpected request fields')
            require(request.url.path.endswith('/models/'+model+':generateContent'))
            config=data.get('generationConfig',{})
            require(config.get('maxOutputTokens')==3000 and config.get('candidateCount')==1 and config.get('thinkingConfig') in [{'thinkingLevel':'LOW'},{'thinking_level':'LOW'}])
            require(config.get('responseMimeType')=='application/json' and len(data.get('contents',[]))==1)
            payload=''.join(p['text'] for p in data['contents'][0]['parts']);instruction=''.join(p['text'] for p in data.get('systemInstruction',{}).get('parts',[]));schema=config.get('responseJsonSchema')
        require(not data.get('tools') and not data.get('tool_choice') and isinstance(payload,str))
        require(payload.encode()==self.case['payload'] and instruction==INSTRUCTIONS,'Actual outgoing input drift')
        require(isinstance(schema,dict) and set(schema.get('properties',{}))=={'summary','findings'},'Unexpected structured-output schema')
        require(len(request.content)<=20000,'Wire input exceeds approved billing bound')
        require(self.key not in request.content.decode(),'Credential content in body refused')
        self.evidence=dict(provider_body_sha256=digest(request.content),semantic_payload_sha256=digest(payload.encode()),instruction_sha256=digest(instruction.encode()),wire_output_schema_sha256=digest(canonical(schema)),requested_model=model)
        # Persist consumption/uncertainty before passing to any real or mock transport.
        from .core import atomic
        atomic(self.ledger.directory/(self.job+'.dispatch.json'),self.evidence)
        from datetime import datetime,timezone
        require(datetime.now(timezone.utc)<self.auth.expires,'Approval expired before dispatch')
        if hasattr(self.auth,'validate_dispatch'):self.auth.validate_dispatch()
        self.ledger.dispatch(self.job)
        response=await self.delegate.handle_async_request(request)
        self.http_status=response.status_code
        if response.status_code==200:
            raw=await response.aread()
            require(len(raw)<=2_000_000,'Oversized provider response')
            body=json.loads(raw)
            review,returned=extract(provider,body)
            safe(review,self.key)
            self.raw_review,self.returned_model=review,returned
            atomic(self.ledger.directory/(self.job+'.raw-findings.json'),dict(surface='provider_structured_pre_filter',review=review))
            require(self.returned_model in self.auth.data['returned_models'][provider],'Unapproved returned model')
            self.usage=usage_from_native(provider,body)
            self.request_id=response.headers.get('x-request-id') or response.headers.get('request-id') or response.headers.get('x-goog-request-id')
            require(self.request_id is None or isinstance(self.request_id,str) and len(self.request_id)<=200)
            safe({'request_id':self.request_id},self.key)
        return response
    async def aclose(self):await self.delegate.aclose()


async def ai_review(provider,case,auth,ledger,job,key,transport):
    require(auth.data['sdk_versions']==sdk_versions(),'SDK versions changed')
    require(key and key.strip(),'Provider credential not configured')
    capture=CaptureTransport(provider,case,auth,ledger,job,key,transport)
    config=dict(enabled=True,api_key=key,model=auth.data['models'][provider],max_files=1,max_diff_characters=3000,max_output_tokens=3000,timeout_seconds=30,max_retries=0)
    if provider=='OpenAI':
        from openai_review_service import ReviewSettings,OpenAIReviewService
        service=OpenAIReviewService(ReviewSettings(**config),capture)
    elif provider=='Anthropic':
        from claude_review_service import ClaudeSettings,ClaudeReviewService
        service=ClaudeReviewService(ClaudeSettings(**config),capture)
    else:
        from gemini_review_service import GeminiSettings,GeminiReviewService
        service=GeminiReviewService(GeminiSettings(**config),capture)
    pr=PullRequestResponse.model_validate(case['pr'])
    selected,coverage=prepare_input(pr,service.settings)
    require(not coverage.partial and len(selected)==1)
    try:
        result=await service.analyze(pr)
        require(capture.evidence and capture.raw_review is not None and capture.usage is not None,'Uncaptured response')
        require(result.model==capture.returned_model,'Model metadata inconsistent')
        require(capture.usage['input_tokens']<=20000 and capture.usage['output_tokens']<=3000,'Usage exceeded approved hold')
        return result,capture
    except BaseException:
        # Preserve only safe structured findings for manual review, never raw body/thoughts.
        if capture.raw_review is not None:
            from .core import atomic
            atomic(ledger.directory/(job+'.raw-findings.json'),dict(surface='provider_structured_pre_filter',review=safe(capture.raw_review,key)))
        raise


class FrozenSource:
    def __init__(self,case):self.case=case
    async def fetch(self,url):
        c=self.case;meta=c['meta'];require(url==meta['pr_url'])
        rows=[StaticFileCoverage(file_path=path,change_status='modified',language={'.py':'Python','.js':'JavaScript','.ts':'TypeScript','.java':'Java','.cs':'C#'}[Path(path).suffix],revision_side=side,analysis_revision=revision,status='analyzed',content_sha256=digest(text.encode()))
              for side,key,revision in [('head','head_files',meta['head_sha']),('baseline','baseline_files',meta['merge_base_sha'])] for path,text in c['static'][key].items()]
        return SourceSnapshot(repository='krenares/ai-pr-review-test-cases',pr_number=meta['pr_number'],head_repository='krenares/ai-pr-review-test-cases',head_sha=meta['head_sha'],base_sha=meta['base_sha'],baseline_sha=meta['merge_base_sha'],changed_files=1,files_not_retrieved=0,files=rows,head_sources=c['static']['head_files'].copy(),baseline_sources=c['static']['baseline_files'].copy())


class CountingAnalyzer:
    def __init__(self,delegate,case,ledger,job,frozen):
        self.delegate,self.case,self.ledger,self.job=delegate,case,ledger,job
        self.version=delegate.version;self.rules_version=delegate.rules_version;self.rules_hash=delegate.rules_hash;self.raw=[]
        require(self.version==frozen.manifest['semgrep']['semgrep_version'] and self.rules_hash==frozen.manifest['semgrep']['rule_file_sha256'] and self.rules_version==frozen.manifest['semgrep']['rule_set'],'Scanner/rules changed')
    async def scan(self,sources,revision):
        side='head' if revision==self.case['meta']['head_sha'] else 'baseline'
        require(revision==self.case['meta']['head_sha'] if side=='head' else revision==self.case['meta']['merge_base_sha'])
        require(sources==self.case['static']['head_files' if side=='head' else 'baseline_files'])
        require(len(sources)==1 and digest(next(iter(sources.values())).encode())==self.case['meta'][side+'_source_sha256'],'Actual scanner source drift')
        self.ledger.dispatch(self.job,scanner=True)
        result=await self.delegate.scan(sources,revision)
        self.raw.extend([dict(side=side,**f.model_dump()) for f in result.findings])
        return result


async def static_review(case,frozen,ledger,job,delegate=None):
    require(digest(canonical(case['static'])+b'\n')==case['meta']['static_input_sha256'],'Static input drift')
    analyzer=CountingAnalyzer(delegate if delegate is not None else SemgrepAnalyzer(),case,ledger,job,frozen)
    try:
        result=await StaticAnalysisService(FrozenSource(case),analyzer).analyze(case['meta']['pr_url'])
        return result,analyzer
    except BaseException:
        if analyzer.raw:
            from .core import atomic
            atomic(ledger.directory/(job+'.raw-findings.json'),safe(dict(surface='scanner_normalized_incomplete',findings=analyzer.raw)))
        raise
