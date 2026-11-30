"""Disposable databases only; no network, scanner or application database operations."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
import json,os,tempfile,unittest
from unittest.mock import patch,Mock
from uuid import uuid4
import httpx
from sqlalchemy import create_engine,select,func,text
from sqlalchemy.orm import sessionmaker
import main
from models import Base
from quota_models import DeveloperPolicy,UsageReservation
from quota_service import QuotaService,PolicyInput,QuotaError
from quota_routes import get_quota_service
from auth_support import seed_user,principal,OWNER,OTHER,sign_in
from test_openai_reviews import pull_request
from openai_review_service import ReviewSettings
from review_schemas import TokenUsage

class QuotaTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  target=os.environ.get('QUOTA_TEST_PG_URL')
  if target:
   self.engine=create_engine(target,hide_parameters=True)
   with self.engine.connect() as c:
    name,port=c.execute(text('SELECT current_database(),inet_server_port()')).one()
    assert name=='quota_isolated' and port==55441,'Refusing non-disposable target'
   Base.metadata.drop_all(self.engine)
  else:self.engine=create_engine('sqlite:///'+self.tmp.name+'/test.db',connect_args={'timeout':10})
  Base.metadata.create_all(self.engine);self.addCleanup(self.engine.dispose)
  seed_user(self.engine,OWNER);seed_user(self.engine,OTHER,role='user')
  self.factory=sessionmaker(self.engine,expire_on_commit=False)
  @contextmanager
  def sessions():
   with self.factory() as s:yield s
  self.clock=[datetime(2026,11,29,tzinfo=timezone.utc)]
  self.service=QuotaService(sessions,lambda:self.clock[0]);self.admin=principal();self.user=principal(OTHER,'user')
  self.data=PolicyInput(fetch_enabled=True,static_enabled=True,ai_enabled=True,providers=['openai'],monthly_reviews=2,monthly_usd='1',input_tokens=250000,output_tokens=1000)
  rates={'openai:gpt-6-luna':dict(input_per_million='1',output_per_million='2',checked_at='2026-11-29T00:00:00+00:00',expires_at='2026-11-30T00:00:00+00:00',accounting='all-input-and-combined-output')}
  self.patch=patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':json.dumps(rates)});self.patch.start();self.addCleanup(self.patch.stop)
 def reserve(self,key=None):return self.service.reserve(self.user,'openai','gpt-6-luna',pull_request(),ReviewSettings(),key or str(uuid4()))
 def test_defaults_zero_and_all_actions_denied(self):
  self.assertEqual(self.service.snapshot(OTHER)['remaining_reviews'],0)
  for action in ('fetch','static','ai'):
   with self.assertRaises(QuotaError):self.service.check(self.user,action)
 def test_admin_only_assignment_and_cross_user_reads(self):
  with self.assertRaises(QuotaError):self.service.assign(self.user,OWNER,self.data)
  self.service.assign(self.admin,OTHER,self.data)
  self.assertEqual(self.service.snapshot(OWNER)['remaining_reviews'],0)
  self.assertEqual(self.service.snapshot(OTHER)['remaining_reviews'],2)
  with self.assertRaises(QuotaError):self.service.check(self.user,'ai','gemini')
 def test_exhaustion_duplicate_and_uncertain_holds_survive_restart(self):
  self.service.assign(self.admin,OTHER,self.data);key=str(uuid4());self.reserve(key)
  with self.assertRaises(QuotaError):self.reserve(key)
  self.reserve()
  with self.assertRaises(QuotaError):self.reserve()
  snapshot=self.service.snapshot(OTHER);self.assertEqual(snapshot['consumed_reviews'],2)
  with self.factory() as s:self.assertEqual(s.scalars(select(UsageReservation.state)).all(),['uncertain','uncertain'])
  self.service.assign(self.admin,OTHER,self.data.model_copy(update={'monthly_reviews':0}))
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],2)
 def test_concurrent_limit_is_atomic(self):
  self.service.assign(self.admin,OTHER,self.data.model_copy(update={'monthly_reviews':1}))
  def attempt(_):
   try:self.reserve();return True
   except QuotaError:return False
  with ThreadPoolExecutor(max_workers=6) as pool:self.assertEqual(sum(pool.map(attempt,range(6))),1)
 def test_budget_token_and_expired_price_fail_closed(self):
  for changes in ({'monthly_usd':'0.00000001'},{'input_tokens':1},{'output_tokens':0}):
   self.service.assign(self.admin,OTHER,self.data.model_copy(update=changes))
   with self.assertRaises(QuotaError):self.reserve()
  self.service.assign(self.admin,OTHER,self.data);self.clock[0]+=timedelta(days=2)
  with self.assertRaises(QuotaError):self.reserve()
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],0)
 def test_complete_and_usage_failure_do_not_refund(self):
  self.service.assign(self.admin,OTHER,self.data);reservation=self.reserve()
  with self.assertRaises(QuotaError):self.service.validate_usage(self.user,reservation,None)
  with self.assertRaises(QuotaError):self.service.validate_usage(principal(),reservation,TokenUsage(input_tokens=1,output_tokens=1,total_tokens=2))
  usage=TokenUsage(input_tokens=10,output_tokens=10,total_tokens=20)
  self.service.validate_usage(self.user,reservation,usage);self.service.complete(self.user,reservation,usage)
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],1)
  with self.assertRaises(QuotaError):self.service.complete(self.user,reservation,usage)
 def test_month_boundary_uses_utc_and_never_recycles_request_keys(self):
  self.service.assign(self.admin,OTHER,self.data);key=str(uuid4());self.reserve(key)
  self.clock[0]=datetime(2026,12,1,tzinfo=timezone.utc)
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],0)
  with self.factory() as s:self.assertEqual(s.scalar(select(func.count()).select_from(UsageReservation)),1)
 def test_revocation_deactivation_and_zero_allowances_prevent_reservation(self):
  self.service.assign(self.admin,OTHER,self.data)
  self.service.assign(self.admin,OTHER,self.data.model_copy(update={'ai_enabled':False}))
  with self.assertRaises(QuotaError):self.reserve()
  self.service.assign(self.admin,OTHER,self.data)
  with self.engine.begin() as c:c.execute(text("UPDATE users SET status='deactivated' WHERE email=:email"),{'email':f'{OTHER.hex[-4:]}@example.com'})
  with self.assertRaises(QuotaError):self.reserve()
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],0)
 def test_pricing_malformed_or_unknown_models_never_reserve(self):
  self.service.assign(self.admin,OTHER,self.data)
  for value in ('{}','invalid','[]','{"openai:gpt-6-luna":null}'):
   with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':value}):
    with self.assertRaises(QuotaError):self.reserve()
  self.assertEqual(self.service.snapshot(OTHER)['consumed_reviews'],0)
 def test_failed_or_crashed_dispatch_is_never_refunded_and_replay_crosses_months(self):
  self.service.assign(self.admin,OTHER,self.data);key=str(uuid4());self.reserve(key)
  old=self.service.snapshot(OTHER)['reserved_usd'];self.clock[0]+=timedelta(hours=1)
  with self.assertRaises(QuotaError):self.reserve(key)
  self.assertEqual(self.service.snapshot(OTHER)['reserved_usd'],old)
  self.clock[0]=datetime(2026,12,1,tzinfo=timezone.utc)
  rates={'openai:gpt-6-luna':dict(input_per_million='1',output_per_million='2',checked_at='2026-12-01T00:00:00+00:00',expires_at='2026-12-02T00:00:00+00:00',accounting='all-input-and-combined-output')}
  with patch.dict(os.environ,{'DEVELOPER_REVIEW_PRICING_JSON':json.dumps(rates)}):
   with self.assertRaises(QuotaError) as e:self.reserve(key)
   self.assertEqual(e.exception.status,409)
 def test_additive_migration_preserves_existing_users(self):
  import importlib.util
  from alembic.migration import MigrationContext
  from alembic.operations import Operations
  path='backend/alembic/versions/0007_developer_quotas.py';spec=importlib.util.spec_from_file_location('migration7',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
  with self.engine.begin() as c:
   UsageReservation.__table__.drop(c);DeveloperPolicy.__table__.drop(c)
   before=c.execute(text('SELECT id,email,role,status FROM users ORDER BY id')).all()
   with Operations.context(MigrationContext.configure(c)):m.upgrade()
   self.assertEqual(c.execute(text('SELECT id,email,role,status FROM users ORDER BY id')).all(),before)
   self.assertEqual(c.execute(text('SELECT count(*) FROM usage_reservations')).scalar(),0)

class QuotaRoutes(unittest.IsolatedAsyncioTestCase):
 async def test_non_admin_cannot_assign_or_publish_and_missing_permission_never_fetches(self):
  sign_in(self,role='user')
  service=Mock();service.check.side_effect=QuotaError(403,'Permission denied.')
  main.app.dependency_overrides[get_quota_service]=lambda:service
  self.addCleanup(main.app.dependency_overrides.pop,get_quota_service,None)
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
   with patch('main.GitHubService') as github:
    result=await client.post('/api/pull-requests/fetch',json={'url':'https://github.com/example/project/pull/1'})
    self.assertEqual(result.status_code,403);github.assert_not_called()
   response=await client.post('/api/admin/allowances/'+str(OTHER),json={})
   self.assertEqual(response.status_code,403);service.assign.assert_not_called()

 async def test_developer_dispatch_reserves_before_call_and_never_replays_failures(self):
  from unittest.mock import AsyncMock
  from review_persistence_service import get_review_store
  from model_catalog import get_model_catalog
  from review_common import AnalysisGuard,AnalysisError
  from database import DatabaseError
  from test_review_persistence import result
  for failure in ('none','provider','persistence'):
   with self.subTest(failure=failure):
    fixture=QuotaTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
    fixture.service.assign(fixture.admin,OTHER,fixture.data)
    sign_in(self,user_id=OTHER,role='user')
    store=Mock();store.save.return_value=uuid4()
    if failure=='persistence':store.save.side_effect=DatabaseError('Synthetic storage failure.')
    catalog=Mock();catalog.resolve=AsyncMock(return_value='gpt-6-luna')
    main.app.dependency_overrides[get_quota_service]=lambda:fixture.service
    main.app.dependency_overrides[get_review_store]=lambda:store
    main.app.dependency_overrides[get_model_catalog]=lambda:catalog
    try:
     async def generated(pr):
      self.assertEqual(fixture.service.snapshot(OTHER)['consumed_reviews'],1)
      if failure=='provider':raise AnalysisError(503,'Synthetic provider failure.')
      return result().model_copy(update={'model':'gpt-6-luna'})
     with patch('main.analysis_guard',AnalysisGuard(0)),patch('main.ReviewSettings.from_environment',return_value=ReviewSettings(enabled=True,api_key='synthetic-nonfunctional')),patch('main.GitHubService.fetch',AsyncMock(return_value=pull_request())),patch('main.OpenAIReviewService.analyze',AsyncMock(side_effect=generated)) as sdk:
      async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
       key=str(uuid4());body={'url':'https://github.com/example/project/pull/42','provider':'openai','model':'gpt-6-luna'}
       response=await client.post('/api/reviews/analyze',json=body,headers={'X-Review-Request-ID':key})
       self.assertEqual(response.status_code,200 if failure=='none' else 503)
       response=await client.post('/api/reviews/analyze',json=body,headers={'X-Review-Request-ID':key})
       self.assertEqual(response.status_code,409);self.assertEqual(sdk.await_count,1)
       self.assertEqual(fixture.service.snapshot(OTHER)['consumed_reviews'],1)
       with fixture.factory() as s:self.assertEqual(s.scalar(select(UsageReservation.state)),'completed' if failure=='none' else 'uncertain')
       if failure!='provider':self.assertEqual(store.save.call_args.kwargs['user_id'],OTHER)
    finally:
     for dep in (get_quota_service,get_review_store,get_model_catalog):main.app.dependency_overrides.pop(dep,None)
