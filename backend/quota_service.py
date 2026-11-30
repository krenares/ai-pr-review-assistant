"""Fail-closed permissions; serialized, permanent pre-dispatch holds. No SDK clients."""
import hashlib
import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from uuid import UUID
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from auth_models import User, AuthEvent
from database import session_scope
from quota_models import DeveloperPolicy, UsageReservation
from review_common import INSTRUCTIONS, prepare_input
from review_pricing import resolve_price, Price, PricingError
from review_schemas import ModelReview

class QuotaError(Exception):
    def __init__(self,status,message):self.status,self.message=status,message;super().__init__(message)
class PolicyInput(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    fetch_enabled: bool=False
    static_enabled: bool=False
    ai_enabled: bool=False
    providers: list[Literal['openai','claude','gemini']]=Field(default_factory=list,max_length=3)
    monthly_reviews: int=Field(default=0,ge=0,le=10000)
    monthly_usd: str=Field(default='0',pattern=r'^\d{1,5}(?:\.\d{1,8})?$')
    input_tokens: int=Field(default=0,ge=0,le=250000)
    output_tokens: int=Field(default=0,ge=0,le=4000)

def reservation_input(pr,settings):
    """One input-bound calculation shared by preview and atomic reservation."""
    selected,coverage=prepare_input(pr,settings)
    payload=json.dumps(dict(repository=pr.repository,number=pr.number,files=selected),ensure_ascii=False)
    bound=2*len((payload+INSTRUCTIONS+json.dumps(ModelReview.model_json_schema())).encode())+4096
    return payload,bound,coverage

def plain_usd(value)->str:
    """Plain fixed-point text; str(Decimal('0.00000000')) would be '0E-8', which clients reject."""
    return format(Decimal(value),'f')

class QuotaService:
    def __init__(self,sessions=session_scope,clock=lambda:datetime.now(timezone.utc)):
        self.sessions,self.clock=sessions,clock
    def user_lock(self,s,user_id):
        # An UPDATE takes a real PostgreSQL row lock, and serializes SQLite writers too.
        if s.execute(update(User).where(User.id==user_id,User.status=='active').values(updated_at=User.updated_at)).rowcount!=1:
            raise QuotaError(403,'An active account is required.')
    def policy(self,s,user_id):return s.get(DeveloperPolicy,user_id)
    def check(self,principal,action,provider=None):
        if principal.is_admin:return None
        with self.sessions() as s:
            p=self.policy(s,principal.id)
            if not p or not getattr(p,action+'_enabled') or provider and provider not in p.providers.split(','):
                raise QuotaError(403,'Your account does not have permission for this action or provider.')
            return PolicyInput(**{k:(p.providers.split(',') if p.providers else []) if k=='providers' else format(p.monthly_usd,'f') if k=='monthly_usd' else getattr(p,k) for k in PolicyInput.model_fields})
    def snapshot(self,user_id):
        with self.sessions() as s:
            if s.get(User,user_id) is None:raise QuotaError(404,'Account not found.')
            p=self.policy(s,user_id)
            policy=PolicyInput() if p is None else PolicyInput(**{k:(p.providers.split(',') if p.providers else []) if k=='providers' else format(p.monthly_usd,'f') if k=='monthly_usd' else getattr(p,k) for k in PolicyInput.model_fields})
            month=self.clock().strftime('%Y-%m')
            count,hold=s.execute(select(func.count(),func.coalesce(func.sum(UsageReservation.hold_usd),0)).where(UsageReservation.user_id==user_id,UsageReservation.month==month)).one()
            return dict(policy=policy.model_dump(),month=month,consumed_reviews=count,reserved_usd=plain_usd(hold),remaining_reviews=max(0,policy.monthly_reviews-count),remaining_usd=plain_usd(max(Decimal(0),Decimal(policy.monthly_usd)-Decimal(hold))))
    def assign(self,admin,user_id,data):
        if not admin.is_admin:raise QuotaError(403,'Administrator access is required.')
        with self.sessions() as s:
            actor=s.get(User,admin.id)
            if not actor or actor.role!='admin' or actor.status!='active':raise QuotaError(403,'Active administrator access is required.')
            # Lock the same row used by reservations, including pending target accounts.
            if s.execute(update(User).where(User.id==user_id).values(updated_at=User.updated_at)).rowcount!=1:raise QuotaError(404,'Account not found.')
            p=self.policy(s,user_id)
            if p is None:p=DeveloperPolicy(user_id=user_id);s.add(p)
            for k,v in data.model_dump().items():setattr(p,k,','.join(sorted(set(v))) if k=='providers' else Decimal(v) if k=='monthly_usd' else v)
            s.add(AuthEvent(user_id=user_id,actor_id=admin.id,event='developer_policy_updated'));s.commit()
        return self.snapshot(user_id)
    def preview(self,principal,provider,model,pr,settings,price):
        """SELECT-only snapshot: no row lock, audit event, reservation or refund."""
        from review_estimate import ReviewEstimate
        now=self.clock();price.valid(now)
        if price.data['provider']!=provider or price.data['model']!=model:raise PricingError('Price identity mismatch.')
        _,bound,coverage=reservation_input(pr,settings)
        reasons=[]
        if not settings.enabled:reasons.append('provider_disabled')
        if not settings.api_key.get_secret_value().strip():reasons.append('credential_missing')
        snapshot=None if principal.is_admin else self.snapshot(principal.id)
        p=snapshot['policy'] if snapshot else None
        cap=min(settings.max_output_tokens,p['output_tokens']) if p else settings.max_output_tokens
        if p:
            if not p['fetch_enabled'] or not p['ai_enabled'] or provider not in p['providers']:reasons.append('permission_denied')
            if bound>p['input_tokens']:reasons.append('input_limit')
            if cap<256:reasons.append('output_limit')
            if snapshot['remaining_reviews']==0:reasons.append('review_limit')
        try:hold=price.reservation(bound,cap)
        except PricingError:hold=None;reasons.append('model_input_limit')
        if p and hold is not None and hold>Decimal(snapshot['remaining_usd']):reasons.append('spend_limit')
        return ReviewEstimate(repository=pr.repository,number=pr.number,provider=provider,model=model,
            max_reservation_usd=plain_usd(hold) if hold is not None else None,input_token_bound=bound,
            input_allowance=p['input_tokens'] if p else None,output_token_cap=cap,
            quota_sufficient=not any(r not in ('provider_disabled','credential_missing') for r in reasons),
            blocking_reasons=reasons,provider_enabled=settings.enabled,planned_files=len(coverage.analyzed_files),
            partial=coverage.partial,pricing_checked_at=price.checked_at,pricing_expires_at=price.expires_at,
            pricing_hash=price.catalog_hash,valid_until=min(now+timedelta(seconds=60),datetime.fromisoformat(price.expires_at)))
    def reserve(self,principal,provider,model,pr,settings,key,expected_price_hash=None):
        if principal.is_admin:return None
        try:key=str(UUID(key))
        except (ValueError,TypeError,AttributeError):raise QuotaError(422,'A unique X-Review-Request-ID is required.') from None
        payload,bound,_=reservation_input(pr,settings)
        try:price=resolve_price(provider,model,self.clock())
        except PricingError:raise QuotaError(503,'Fresh verified pricing is unavailable for this exact model.') from None
        if expected_price_hash is not None and price.catalog_hash!=expected_price_hash:raise QuotaError(503,'Pricing changed before reservation. No provider request was made.')
        with self.sessions() as s:
            self.user_lock(s,principal.id)
            try:price.valid(self.clock())
            except PricingError:raise QuotaError(503,'Pricing expired before reservation.') from None
            p=self.policy(s,principal.id)
            if not p or not p.fetch_enabled or not p.ai_enabled or provider not in p.providers.split(','):raise QuotaError(403,'AI review permission is unavailable.')
            if bound>p.input_tokens or p.output_tokens<256:raise QuotaError(403,'The review exceeds your token allowance.')
            cap=min(p.output_tokens,settings.max_output_tokens)

            try:hold=price.reservation(bound,cap)
            except PricingError:raise QuotaError(403,'Input or output exceeds the priced model scope.') from None
            if s.scalar(select(UsageReservation.id).where(UsageReservation.user_id==principal.id,UsageReservation.request_key==key)):raise QuotaError(409,'This request has already consumed a reservation. Do not retry.')
            month=self.clock().strftime('%Y-%m')
            count,total=s.execute(select(func.count(),func.coalesce(func.sum(UsageReservation.hold_usd),0)).where(UsageReservation.user_id==principal.id,UsageReservation.month==month)).one()
            if count>=p.monthly_reviews or total+hold>p.monthly_usd:raise QuotaError(429,'Your monthly review or estimated spending allowance is exhausted.')
            record=UsageReservation(user_id=principal.id,request_key=key,month=month,provider=provider,model=model,payload_hash=hashlib.sha256(payload.encode()).hexdigest(),hold_usd=hold,input_bound=bound,output_cap=cap,state='uncertain',pricing_json=json.dumps(price.snapshot()))
            s.add(record);s.commit();return record.id,cap
    def validate_usage(self,principal,reservation,usage):
        if reservation is None:return
        with self.sessions() as s:
            record=s.get(UsageReservation,reservation[0])
            if not record or record.user_id!=principal.id or record.state!='uncertain' or not usage or usage.input_tokens>record.input_bound or usage.output_tokens>record.output_cap or usage.total_tokens!=usage.input_tokens+usage.output_tokens:
                raise QuotaError(502,'Provider usage could not be verified within the reservation. Do not retry.')
    def complete(self,principal,reservation,usage):
        if reservation is None:return
        self.validate_usage(principal,reservation,usage)
        with self.sessions() as s:
            self.user_lock(s,principal.id)
            record=s.get(UsageReservation,reservation[0])
            if not record or record.user_id!=principal.id or record.state!='uncertain':raise QuotaError(409,'Reservation verification failed.')
            snapshot=json.loads(record.pricing_json)
            if snapshot.get('schema_version')!=2:raise QuotaError(409,'Historical reservation requires its original accounting policy.')
            price=Price(snapshot,snapshot['checked_at'],snapshot['expires_at'],snapshot['catalog_hash'])
            try:estimate=price.reservation(usage.input_tokens,usage.output_tokens)
            except PricingError:raise QuotaError(502,'Billable usage could not be estimated.') from None
            if estimate>record.hold_usd:raise QuotaError(502,'Usage exceeds its reserved estimate. Do not retry.')
            record.state='completed'
            record.usage_json=json.dumps(dict(**usage.model_dump(),estimate_usd=str(estimate),estimate_kind='usage_based_upper_bound',cache_breakdown='unavailable_in_normalized_result',output_accounting='response_and_thinking_combined'))
            s.commit()

_service=QuotaService()
def get_quota_service():return _service
