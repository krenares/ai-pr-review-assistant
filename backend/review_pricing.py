"""Versioned direct-API text pricing. No SDK, network, secrets or database writes."""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_UP
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

CATALOG=Path(__file__).with_name('pricing')/'models.json'
SOURCES={'openai':'developers.openai.com','claude':'platform.claude.com','gemini':'aistudio.google.com'}
MILLION=Decimal(1000000)
MAX_VALIDITY=timedelta(hours=24)
# Temporary, owner-approved exception for the 2026-12-02 capstone presentation: a catalog that
# expires no later than 2026-12-02 23:59 CST (2026-12-03 05:59 UTC) may be valid for up to 56 hours
# (verified on Dec 1, covering all of Dec 2). It cannot outlive that instant, so after it the
# normal 24-hour limit applies to every catalog. Prices must still be verified; nothing else changes.
PRESENTATION_EXPIRY=datetime(2026,12,3,5,59,tzinfo=timezone.utc)
PRESENTATION_MAX_VALIDITY=timedelta(hours=56)
def max_validity(expires):
    return PRESENTATION_MAX_VALIDITY if expires<=PRESENTATION_EXPIRY else MAX_VALIDITY
class PricingError(Exception):pass

def money(n):return n.quantize(Decimal('.00000001'),rounding=ROUND_UP)
def rate(v):
    if not isinstance(v,str):raise PricingError('Prices must be decimal strings.')
    try:n=Decimal(v)
    except ArithmeticError:raise PricingError('Invalid model pricing.') from None
    if not n.is_finite() or n<0 or n>10000:raise PricingError('Invalid model pricing.')
    return n

def date(value):
    try:d=datetime.fromisoformat(value)
    except (ValueError,TypeError):raise PricingError('Invalid pricing verification time.') from None
    if d.tzinfo is None:raise PricingError('Pricing timestamps require timezone offsets.')
    return d

@dataclass(frozen=True)
class Price:
    data:dict
    checked_at:str
    expires_at:str
    catalog_hash:str
    def valid(self,now):
        if not date(self.checked_at)<=now<date(self.expires_at):raise PricingError('Model pricing has expired or is not yet verified.')
    def snapshot(self):return dict(schema_version=2,currency='USD',billing_mode='direct-standard-text-no-tools',checked_at=self.checked_at,expires_at=self.expires_at,catalog_hash=self.catalog_hash,**self.data)
    def rates(self,input_tokens):
        if type(input_tokens) is not int or input_tokens<0 or input_tokens>self.data['max_input']:raise PricingError('Input exceeds the priced review scope.')
        t=next(t for t in reversed(self.data['tiers']) if input_tokens>t['over'] or t['over']==0)
        rates={k:rate(t[k]) for k in ('input','output','cached_read','cache_write_short','cache_write_long')}
        # Reserve announced uplifts too: date-only provider cutovers do not state an exact timezone.
        for key in ('input','output','cached_read'):
            if self.data.get('announced') and date(self.expires_at)>=date(self.data['announced']['effective']+'T00:00:00+14:00'):rates[key]=max(rates[key],rate(self.data['announced'][key]))
        return rates
    def reservation(self,input_tokens,output_tokens):
        if type(output_tokens) is not int or not 0<=output_tokens<=4000:raise PricingError('Output exceeds the priced review scope.')
        r=self.rates(input_tokens)
        return money((max(r['input'],r['cached_read'],r['cache_write_short'],r['cache_write_long'])*input_tokens+r['output']*output_tokens)/MILLION)
    def itemized(self,total_input,output,*,cached_read=0,write_short=0,write_long=0):
        # Input totals INCLUDE cache partitions for all providers after normalization.
        values=(total_input,output,cached_read,write_short,write_long)
        if any(type(v) is not int or v<0 for v in values) or cached_read+write_short+write_long>total_input:raise PricingError('Inconsistent billable token partitions.')
        r=self.rates(total_input)
        if output>4000:raise PricingError('Output exceeds the priced review scope.')
        if (write_short and not r['cache_write_short']) or (write_long and not r['cache_write_long']):raise PricingError('Cache-write accounting is unsupported for this model.')
        ordinary=total_input-cached_read-write_short-write_long
        return money((r['input']*ordinary+r['cached_read']*cached_read+r['cache_write_short']*write_short+r['cache_write_long']*write_long+r['output']*output)/MILLION)

def resolve_price(provider,model,now=None):
    now=now or datetime.now(timezone.utc)
    try:
        override=os.getenv('DEVELOPER_REVIEW_PRICING_JSON','').strip()
        raw=override.encode() if override else CATALOG.read_bytes()
        if len(raw)>200000:raise PricingError('Pricing catalog exceeds the safe size.')
        def unique(pairs):
            d={}
            for k,v in pairs:
                if k in d:raise PricingError('Duplicate pricing identifiers.')
                d[k]=v
            return d
        doc=json.loads(raw,object_pairs_hook=unique)
        if doc['schema_version']!=2 or doc['currency']!='USD' or doc['billing_mode']!='direct-standard-text-no-tools':raise PricingError('Unsupported pricing/accounting version.')
        if set(doc)!={'schema_version','currency','billing_mode','checked_at','expires_at','models'}:raise PricingError('Unknown pricing document fields.')
        checked,expires=date(doc['checked_at']),date(doc['expires_at'])
        if not timedelta(0)<expires-checked<=max_validity(expires):raise PricingError('Pricing validity may not exceed 24 hours.')
        d=doc['models'][provider+':'+model]
        if d['provider']!=provider or d['model']!=model:raise PricingError('Model price identity mismatch.')
        if set(d)-{'provider','model','source','max_input','tiers','announced','cache_storage_per_million_hour'}:raise PricingError('Unknown pricing fields.')
        source=urlsplit(d['source'])
        if source.scheme!='https' or source.netloc!=SOURCES[provider] or source.query or source.fragment:raise PricingError('An official provider pricing source is required.')
        if type(d['max_input']) is not int or not 0<d['max_input']<=250000:raise PricingError('Unsupported input pricing scope.')
        tiers=d['tiers']
        if not isinstance(tiers,list) or not 1<=len(tiers)<=4 or tiers[0]['over']!=0:raise PricingError('Invalid pricing tiers.')
        thresholds=[]
        previous=None
        for t in tiers:
            if type(t['over']) is not int or t['over']<0:raise PricingError('Invalid pricing threshold.')
            if set(t)!={'over','input','output','cached_read','cache_write_short','cache_write_long'}:raise PricingError('Unknown tier fields.')
            thresholds.append(t['over'])
            r={k:rate(t[k]) for k in ('input','output','cached_read','cache_write_short','cache_write_long')}
            if not r['input'] or not r['output'] or r['cached_read']>r['input']:raise PricingError('Invalid input/output/cache rate.')
            if previous and any(r[k]<previous[k] for k in r):raise PricingError('Discounted tiers require a reviewed reservation policy.')
            previous=r
        if thresholds!=sorted(set(thresholds)):raise PricingError('Pricing tiers must be ordered and unique.')
        if d.get('cache_storage_per_million_hour'):rate(d['cache_storage_per_million_hour'])
        if d.get('announced'):
            if set(d['announced'])!={'effective','input','output','cached_read'}:raise PricingError('Unknown announced pricing fields.')
            for k in ('input','output','cached_read'):rate(d['announced'][k])
            datetime.strptime(d['announced']['effective'],'%Y-%m-%d')
        price=Price(d,doc['checked_at'],doc['expires_at'],hashlib.sha256(raw).hexdigest());price.valid(now)
        if len(json.dumps(price.snapshot()))>1900:raise PricingError('Pricing snapshot exceeds storage bounds.')
        return price
    except PricingError:raise
    except (KeyError,TypeError,ValueError,OSError,AttributeError):raise PricingError('Verified pricing is unavailable for this exact model.') from None

if __name__=='__main__':
    document=json.loads(CATALOG.read_text())
    for key in document['models']:
        provider,model=key.split(':',1);resolve_price(provider,model)
    print('Verified pricing catalog valid:',len(document['models']),'exact model IDs; no provider requests made.')
