"""Application-only billing envelope; frozen provider adapters remain untouched."""
import json
import httpx2
from review_common import AnalysisError
from review_pricing import resolve_price, PricingError

HOSTS={'openai':'api.openai.com','claude':'api.anthropic.com','gemini':'generativelanguage.googleapis.com'}
class StandardReviewTransport(httpx2.AsyncBaseTransport):
    def __init__(self,provider,model,output_cap,delegate=None,*,expected_hash=None):
        self.provider,self.model,self.output_cap=provider,model,output_cap
        self.expected_hash=expected_hash or resolve_price(provider,model).catalog_hash
        self.delegate=delegate or httpx2.AsyncHTTPTransport(retries=0)
        self.consumed=False
    async def handle_async_request(self,request):
        if self.consumed:raise AnalysisError(502,'A review request has already been attempted. No retry is permitted.')
        self.consumed=True
        try:
            # Recheck freshness immediately before dispatch, after GitHub/storage work.
            price=resolve_price(self.provider,self.model)
            if price.catalog_hash!=self.expected_hash:raise ValueError()
            # Also bound admin requests, which are exempt from developer allowances.
            price.rates(2*len(request.content)+4096)
            self.input_scope=price.data['max_input']
            if request.method!='POST' or request.url.scheme!='https' or request.url.host!=HOSTS[self.provider]:raise ValueError()
            body=json.loads(request.content)
            if any(body.get(k) for k in ('tools','cachedContent','cached_content','background','stream','inference_geo')):raise ValueError()
            if self.provider=='gemini':
                if not request.url.path.endswith('/models/'+self.model+':generateContent') or body['generationConfig']['maxOutputTokens']!=self.output_cap:raise ValueError()
                if body['generationConfig'].get('serviceTier') not in (None,'standard','STANDARD'):raise ValueError()
            else:
                expected='/v1/responses' if self.provider=='openai' else '/v1/messages'
                if request.url.path!=expected or body['model']!=self.model:raise ValueError()
                if body['max_output_tokens' if self.provider=='openai' else 'max_tokens']!=self.output_cap:raise ValueError()
                if body.get('service_tier') not in (None,'default','standard_only'):raise ValueError()
                body['service_tier']='default' if self.provider=='openai' else 'standard_only'
                headers={k:v for k,v in request.headers.items() if k.lower()!='content-length'}
                request=httpx2.Request(request.method,request.url,headers=headers,content=json.dumps(body).encode(),extensions=request.extensions)
        except (PricingError,KeyError,ValueError,TypeError,AttributeError):raise AnalysisError(502,'The request is outside the approved standard text billing scope.') from None
        response=await self.delegate.handle_async_request(request)
        data=bytearray()
        try:
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data)>2_000_000:raise AnalysisError(502,'Provider response exceeded safe review limits.')
        finally:await response.aclose()
        if response.status_code==200:
            try:
                value=json.loads(data)
                self.validate_usage(value)
                tier=value.get('service_tier') if self.provider=='openai' else value.get('usage',{}).get('service_tier') if self.provider=='claude' else value.get('serviceTier')
                if tier not in (None,'default','standard','STANDARD'):raise ValueError()
                actual=value.get('modelVersion' if self.provider=='gemini' else 'model')
                aliases={'claude-haiku-4-5':'claude-haiku-4-5-20251001','claude-opus-4-5':'claude-opus-4-5-20251101'}
                if not isinstance(actual,str) or actual not in (self.model,aliases.get(self.model)):raise ValueError()
            except (KeyError,ValueError,TypeError,AttributeError):raise AnalysisError(502,'The returned model, usage or service tier has unverified billing. No retry was made.') from None
        # aiter_bytes() already decoded gzip/deflate bodies. Forwarding the original transfer headers
        # would make the SDK decode plain JSON again (DecodingError, reported as "unreachable").
        headers=[(k,v) for k,v in response.headers.multi_items() if k.lower() not in ('content-encoding','content-length','transfer-encoding')]
        return httpx2.Response(response.status_code,headers=headers,content=bytes(data),request=request,extensions=response.extensions)
    def validate_usage(self,value):
        """Verify billing counters before SDK normalization discards cache detail."""
        def count(d,key,optional=False):
            n=d.get(key,0 if optional else None)
            if type(n) is not int or n<0:raise ValueError()
            return n
        if self.provider=='gemini':
            u=value['usageMetadata']
            i=count(u,'promptTokenCount');o=count(u,'candidatesTokenCount')+count(u,'thoughtsTokenCount',True)
            if count(u,'cachedContentTokenCount',True)>i or count(u,'toolUsePromptTokenCount',True):raise ValueError()
            if count(u,'totalTokenCount')!=i+o:raise ValueError()
        elif self.provider=='claude':
            u=value['usage'];written=count(u,'cache_creation_input_tokens',True)
            i=count(u,'input_tokens')+written+count(u,'cache_read_input_tokens',True);o=count(u,'output_tokens')
            if u.get('cache_creation') is not None:
                detail=u['cache_creation']
                if count(detail,'ephemeral_5m_input_tokens',True)+count(detail,'ephemeral_1h_input_tokens',True)!=written:raise ValueError()
        else:
            u=value['usage'];i=count(u,'input_tokens');o=count(u,'output_tokens')
            if count(u,'total_tokens')!=i+o:raise ValueError()
            if u.get('input_tokens_details') is not None and count(u['input_tokens_details'],'cached_tokens',True)>i:raise ValueError()
            if u.get('output_tokens_details') is not None and count(u['output_tokens_details'],'reasoning_tokens',True)>o:raise ValueError()
        if i>self.input_scope or o>self.output_cap:raise ValueError()
    async def aclose(self):await self.delegate.aclose()
