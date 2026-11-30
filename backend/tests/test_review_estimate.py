"""Isolated quota lifecycle and SELECT-only previews; synthetic external responses."""
import json
import unittest
from unittest.mock import patch,Mock,AsyncMock
from uuid import uuid4
import httpx
from sqlalchemy import select,func,text,event
import main
import test_quotas as quotas
from auth_support import sign_in,OTHER,OWNER
from auth_routes import current_principal
from quota_service import QuotaError,get_quota_service,reservation_input
from quota_models import UsageReservation
from review_pricing import resolve_price,PricingError
from review_persistence_service import ReviewPersistenceService,get_review_store
from model_catalog import get_model_catalog
from models import Review
from review_common import AnalysisGuard
from test_openai_reviews import pull_request,ReviewSettings
from test_review_persistence import result

class EstimateTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  f=self.f=quotas.QuotaTests();f.setUp();self.addCleanup(f.doCleanups)
  f.service.assign(f.admin,OTHER,f.data.model_copy(update={'monthly_reviews':5,'input_tokens':20000,'output_tokens':1500}))
  sign_in(self,user_id=OTHER,role='user')
  self.settings=ReviewSettings(enabled=False,api_key='mock-only',max_output_tokens=1500)
  self.catalog=Mock();self.catalog.resolve=AsyncMock(return_value='gpt-6-luna')
  main.app.dependency_overrides[get_quota_service]=lambda:f.service
  main.app.dependency_overrides[get_model_catalog]=lambda:self.catalog
  self.addCleanup(main.app.dependency_overrides.pop,get_quota_service,None)
  self.addCleanup(main.app.dependency_overrides.pop,get_model_catalog,None)
  self.stack=[]
  for target,value in [('main.ReviewSettings.from_environment',self.settings),('main.GitHubService.fetch',pull_request())]:
   p=patch(target,return_value=value);self.stack.append(p);p.start();self.addCleanup(p.stop)
  p=patch('main.resolve_price',lambda a,b:resolve_price(a,b,f.clock[0]));p.start();self.addCleanup(p.stop)
  self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test')
  self.addAsyncCleanup(self.client.aclose)
  self.body={'url':'https://github.com/example/project/pull/42','provider':'openai','model':'gpt-6-luna'}
 async def preview(self):return await self.client.post('/api/reviews/estimate',json=self.body)
 async def test_disabled_preview_is_read_only_and_matches_actual_enforced_terms(self):
  queries=[]
  def trace(c,cur,sql,params,ctx,many):queries.append(sql.strip().split()[0].upper())
  event.listen(self.f.engine,'before_cursor_execute',trace)
  with patch('main.OpenAIReviewService') as ai,patch('main.analysis_guard',AnalysisGuard(0)) as guard:
   r=await self.preview()
   self.assertEqual(r.status_code,200);d=r.json();self.assertFalse(d['provider_enabled']);self.assertTrue(d['quota_sufficient'])
   self.assertEqual(d['blocking_reasons'],['provider_disabled']);self.assertEqual(r.headers['cache-control'],'no-store')
   self.assertTrue(all(q=='SELECT' for q in queries));ai.assert_not_called();self.assertEqual(guard.last_started,float('-inf'))
  event.remove(self.f.engine,'before_cursor_execute',trace)
  reservation=self.f.reserve()
  with self.f.factory() as s:
   stored=s.get(UsageReservation,reservation[0]);self.assertEqual(stored.input_bound,d['input_token_bound']);self.assertEqual(stored.output_cap,d['output_token_cap']);self.assertEqual(str(stored.hold_usd),d['max_reservation_usd'])
 async def test_real_five_thousand_cap_is_blocked_without_reservation(self):
  self.f.service.assign(self.f.admin,OTHER,self.f.data.model_copy(update={'monthly_reviews':5,'input_tokens':5000,'output_tokens':1500}))
  r=await self.preview();self.assertEqual(r.status_code,200);d=r.json()
  self.assertIn('input_limit',d['blocking_reasons']);self.assertGreater(d['input_token_bound'],9092);self.assertEqual(d['input_allowance'],5000)
  self.assertFalse(d['quota_sufficient']);self.assertEqual(self.f.service.snapshot(OTHER)['consumed_reviews'],0)
 async def test_exhaustion_and_insufficient_budget_show_explicit_reasons(self):
  for update,reason in [({'monthly_reviews':0},'review_limit'),({'monthly_usd':'0.00000001'},'spend_limit'),({'output_tokens':0},'output_limit')]:
   self.f.service.assign(self.f.admin,OTHER,self.f.data.model_copy(update=update))
   d=(await self.preview()).json();self.assertIn(reason,d['blocking_reasons']);self.assertFalse(d['quota_sufficient'])
  self.assertEqual(self.f.service.snapshot(OTHER)['consumed_reviews'],0)
 async def test_expired_unknown_price_or_unapproved_model_cannot_fetch_or_dispatch(self):
  with patch('main.resolve_price',side_effect=PricingError()),patch('main.GitHubService.fetch') as github:
   self.assertEqual((await self.preview()).status_code,503);github.assert_not_called()
  with patch('main.GitHubService.fetch') as github:
   self.assertEqual((await self.client.post('/api/reviews/estimate',json=dict(self.body,model='unapproved'))).status_code,422)
   self.assertEqual((await self.client.post('/api/reviews/estimate',json=dict(self.body,provider='gemini',model='gemini-3.6-flash'))).status_code,403);github.assert_not_called()
 async def test_previews_never_consume_count_even_when_repeated_and_no_global_enable(self):
  for _ in range(3):self.assertEqual((await self.preview()).status_code,200)
  self.assertFalse(self.settings.enabled);self.assertEqual(self.f.service.snapshot(OTHER)['consumed_reviews'],0)
 async def test_developer_cannot_manage_quota_read_another_owner_or_anonymous_preview(self):
  self.assertEqual((await self.client.get('/api/admin/allowances/'+str(OWNER))).status_code,403)
  self.assertEqual((await self.client.post('/api/admin/allowances/'+str(OTHER),json={})).status_code,403)
  self.assertEqual((await self.client.get('/api/admin/users')).status_code,403)
  main.app.dependency_overrides.pop(current_principal,None)
  self.assertEqual((await self.preview()).status_code,401)
 async def test_successful_developer_review_has_one_reservation_owned_saved_review_and_remaining_allowance(self):
  f=self.f
  with f.engine.begin() as c:
   c.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'));c.execute(text("INSERT INTO alembic_version VALUES ('0007_developer_quotas')"))
  store=ReviewPersistenceService(f.service.sessions)
  main.app.dependency_overrides[get_review_store]=lambda:store;self.addCleanup(main.app.dependency_overrides.pop,get_review_store,None)
  async def generate(pr):
   self.assertEqual(f.service.snapshot(OTHER)['consumed_reviews'],1)
   return result().model_copy(update={'model':'gpt-6-luna'})
  key=str(uuid4())
  with patch('review_persistence_service.verify_database_target'),patch('main.analysis_guard',AnalysisGuard(0)),patch('main.ReviewSettings.from_environment',return_value=self.settings.model_copy(update={'enabled':True})),patch('main.OpenAIReviewService.analyze',AsyncMock(side_effect=generate)) as ai:
   r=await self.client.post('/api/reviews/analyze',json=self.body,headers={'X-Review-Request-ID':key})
   self.assertEqual(r.status_code,200,r.text)
   saved_id=r.headers['Location'].split('/')[-1]
   with f.factory() as s:
    self.assertEqual(s.scalar(select(func.count()).select_from(UsageReservation)),1)
    self.assertEqual(s.scalar(select(func.count()).select_from(Review)),1)
    reservation=s.scalar(select(UsageReservation));self.assertEqual(reservation.state,'completed');self.assertEqual(json.loads(reservation.usage_json)['total_tokens'],15)
    self.assertEqual(s.scalar(select(Review.user_id)),OTHER)
   self.assertEqual((await self.client.get('/api/reviews/'+saved_id)).status_code,200)
   # The same saved record is inaccessible to the other account, even an admin workspace.
   main.app.dependency_overrides[current_principal]=lambda:f.admin
   self.assertEqual((await self.client.get('/api/reviews/'+saved_id)).status_code,404)
   main.app.dependency_overrides[current_principal]=lambda:f.user
   self.assertEqual(f.service.snapshot(OTHER)['remaining_reviews'],4)
   self.assertLess(float(f.service.snapshot(OTHER)['remaining_usd']),1)
   replay=await self.client.post('/api/reviews/analyze',json=self.body,headers={'X-Review-Request-ID':key})
   self.assertEqual(replay.status_code,409);self.assertEqual(ai.await_count,1)
