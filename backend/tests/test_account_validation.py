"""Real local .eml delivery and isolated account/OAuth safety regressions. No external calls."""
import asyncio
from datetime import timedelta
from email import policy
from email.parser import BytesParser
import logging
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from sqlalchemy import select,text
import httpx
import main
import test_account_features as f
from auth_service import device_label
from auth_models import User,UserSession
from account_models import SessionDevice,GitHubOAuthState,GitHubConnection
from email_service import Mailer,EmailSettings,Message,get_mailer
from account_logging import OAuthAccessFilter,install_oauth_log_redaction
from github_oauth import GitHubOAuthError

CHROME='Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/150.0.0.0 Safari/537.36'
class DeviceAndLoggingTests(f.FeatureFixture,unittest.TestCase):
 def test_current_legacy_session_gets_transient_label_without_backfill(self):
  self.account('legacy@example.com')
  a=self.service.login('legacy@example.com',f.PASSWORD,'c').principal
  b=self.service.login('legacy@example.com',f.PASSWORD,'c').principal
  self.assertEqual(self.count(SessionDevice),0)
  rows={s.id:s for s in self.service.sessions_for(a,CHROME)}
  self.assertEqual(rows[a.session_id].device,'Chrome on macOS');self.assertIsNone(rows[b.session_id].device)
  self.assertEqual(self.count(SessionDevice),0)
 def test_supported_mobile_desktop_agents_and_untrusted_values(self):
  agents={CHROME:'Chrome on macOS','Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) EdgiOS/150.0 Mobile Safari/605.1':'Edge on iOS',
   'Mozilla/5.0 (Linux; Android 16) Chrome/150 EdgA/150':'Edge on Android',
   'Mozilla/5.0 (Linux; Android 16) SamsungBrowser/30 Chrome/150 Safari/537':'Samsung Internet on Android',
   'Mozilla/5.0 (iPad; CPU OS 18_0) FxiOS/150 Mobile Safari/605':'Firefox on iPadOS',
   'Mozilla/5.0 (iPhone) OPiOS/80 Safari/605':'Opera on iOS','Mozilla/5.0 (X11; CrOS x86_64) Chrome/150':'Chrome on ChromeOS'}
  for agent,label in agents.items():
   with self.subTest(label=label):self.assertEqual(device_label(agent),label)
  self.assertIsNone(device_label('x'*512+CHROME));self.assertIsNone(device_label('untrusted <script>'))
 def test_access_filter_scrubs_only_callback_query_before_formatting(self):
  filt=OAuthAccessFilter()
  for target in ['/api/github/oauth/callback?code=private-code&state=private-state','/%61pi/github/oauth/callback?code=private-code','/api/github/oauth/callback/?code=private-code']:
   r=logging.LogRecord('uvicorn.access',20,'',1,'%s - "%s %s HTTP/%s" %s',('loopback','GET',target,'1.1',303),None)
   self.assertTrue(filt.filter(r));self.assertNotIn('private-',r.getMessage());self.assertNotIn('?',r.getMessage())
  r=logging.LogRecord('uvicorn.access',20,'',1,'%s',('ordinary request',),None);self.assertTrue(filt.filter(r))
  install_oauth_log_redaction();install_oauth_log_redaction()
  self.assertEqual(sum(isinstance(x,OAuthAccessFilter) for x in logging.getLogger('uvicorn.access').filters),1)

class OutboxFlowTests(f.ApiFixture,unittest.IsolatedAsyncioTestCase):
 def setUp(self):
  super().setUp()
  with self.engine.begin() as c:c.execute(text("UPDATE alembic_version SET version_num='0008_account_integrations'"))
  local_cookie=patch.dict('os.environ',{'SESSION_COOKIE_SECURE':'false'});local_cookie.start();self.addCleanup(local_cookie.stop)
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.outbox=Path(self.tmp.name)/'mail'
  self.mailer=Mailer(EmailSettings(delivery='outbox',outbox_dir=self.outbox))
  main.app.dependency_overrides[get_mailer]=lambda:self.mailer
  self.addCleanup(main.app.dependency_overrides.pop,get_mailer,None)
 async def sign_in(self,client,email):
  response=await client.post('/api/auth/login',json={'email':email,'password':f.PASSWORD})
  self.assertEqual(response.status_code,200)
  return response.json()['csrf_token']  # Real HTTP cookie jar; no fabricated cookies.
 def account(self,email,**kwargs):return f.verified_account(self,email,**kwargs)
 def messages(self):
  return [BytesParser(policy=policy.default).parsebytes(p.read_bytes()) for p in self.outbox.glob('*.eml')]
 def link(self,subject):
  messages=[m for m in self.messages() if m['Subject']==subject]
  self.assertEqual(len(messages),1)
  return f.TOKEN.search(messages[0].get_body(preferencelist=('plain',)).get_content()).group(1)
 async def test_full_http_registration_to_login_profile_password_reset_email_and_logout_with_local_delivery(self):
  self.account('admin@example.com',role='admin')
  async with self.client() as dev,self.client() as admin,self.client() as public:
   r=await dev.post('/api/auth/register',json={'email':'fresh@example.com','display_name':'Fresh','password':f.PASSWORD})
   self.assertEqual(r.status_code,202);self.assertEqual(len(self.messages()),1)
   self.assertEqual((await dev.post('/api/auth/login',json={'email':'fresh@example.com','password':f.PASSWORD})).status_code,403)
   csrf=await self.sign_in(admin,'admin@example.com')
   users=(await admin.get('/api/admin/users')).json();uid=next(u['id'] for u in users if u['email']=='fresh@example.com')
   self.assertEqual((await admin.post(f'/api/admin/users/{uid}/approve',headers={'X-CSRF-Token':csrf})).status_code,409)
   r=await public.post('/api/auth/verify-email',json={'token':self.link('Verify your email address')});self.assertEqual(r.json()['status'],'verified')
   self.assertEqual((await dev.post('/api/auth/login',json={'email':'fresh@example.com','password':f.PASSWORD})).status_code,403)
   self.assertEqual((await admin.post(f'/api/admin/users/{uid}/approve',headers={'X-CSRF-Token':csrf})).status_code,200)
   dev.headers['User-Agent']=CHROME
   token=await self.sign_in(dev,'fresh@example.com')
   headers={'X-CSRF-Token':token}
   self.assertEqual((await dev.get('/api/account/sessions')).json()[0]['device'],'Chrome on macOS')
   r=await dev.post('/api/account/profile',json={'display_name':'Updated developer'},headers=headers);self.assertEqual(r.json()['display_name'],'Updated developer')
   changed='New-synthetic-passphrase-1234'
   r=await dev.post('/api/account/password',json={'current_password':f.PASSWORD,'new_password':changed},headers=headers)
   self.assertEqual(r.status_code,200);headers={'X-CSRF-Token':r.json()['csrf_token']}
   self.assertTrue(any(m['Subject']=='Your password was changed' for m in self.messages()))
   self.assertEqual((await public.post('/api/auth/password-reset/request',json={'email':'fresh@example.com'})).status_code,202)
   reset=self.link('Reset your password');reset_password='Reset-synthetic-passphrase-6789'
   r=await public.post('/api/auth/password-reset/confirm',json={'token':reset,'password':reset_password});self.assertEqual(r.status_code,200)
   self.assertEqual((await dev.get('/api/auth/session')).status_code,401)
   self.assertEqual((await public.post('/api/auth/password-reset/confirm',json={'token':reset,'password':changed})).status_code,400)
   r=await dev.post('/api/auth/login',json={'email':'fresh@example.com','password':reset_password});self.assertEqual(r.status_code,200);headers={'X-CSRF-Token':r.json()['csrf_token']}
   r=await dev.post('/api/account/email',json={'new_email':'changed@example.com','current_password':reset_password},headers=headers);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['delivery'],'sent')
   self.assertEqual((await dev.get('/api/account/email')).json()['email'],'fresh@example.com')
   r=await public.post('/api/auth/verify-email',json={'token':self.link('Confirm your new email address')});self.assertEqual(r.json()['status'],'email_changed')
   self.assertEqual((await dev.get('/api/auth/session')).status_code,401)
   r=await dev.post('/api/auth/login',json={'email':'changed@example.com','password':reset_password});self.assertEqual(r.status_code,200)
   self.assertEqual((await dev.post('/api/auth/logout',headers={'X-CSRF-Token':r.json()['csrf_token']})).status_code,204)
   self.assertEqual((await dev.get('/api/auth/session')).status_code,401)
  for path in self.outbox.glob('*.eml'):self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
  self.assertEqual(stat.S_IMODE(self.outbox.stat().st_mode),0o700)
  with self.factory() as s:
   account=s.scalar(select(User).where(User.email=='changed@example.com'))
   self.assertEqual((account.role,account.status),('user','active'))
 async def test_legacy_current_browser_hint_over_http_does_not_backfill(self):
  self.account('legacy@example.com')
  async with self.client() as client:
   await self.sign_in(client,'legacy@example.com')
   self.assertEqual(self.count(SessionDevice),0)
   r=await client.get('/api/account/sessions',headers={'User-Agent':CHROME})
   self.assertEqual(r.status_code,200);self.assertEqual(r.json()[0]['device'],'Chrome on macOS')
   self.assertEqual(self.count(SessionDevice),0)
 def test_outbox_repairs_permissions_and_refuses_symlink(self):
  self.outbox.mkdir(mode=0o755)
  self.assertEqual(self.mailer.send(Message('a@example.com','Subject','Synthetic body')),'sent')
  self.assertEqual(stat.S_IMODE(self.outbox.stat().st_mode),0o700)
  link=Path(self.tmp.name)/'symlink';link.symlink_to(self.outbox,target_is_directory=True)
  with self.assertLogs('email_service',logging.WARNING):
   self.assertEqual(Mailer(EmailSettings(outbox_dir=link)).send(Message('a@example.com','Subject','Private link')),'failed')

class OAuthSafetyTests(f.GitHubFixture,unittest.IsolatedAsyncioTestCase):
 async def connect(self):
  _,q=self.start();self.assertEqual(await self.oauth.complete(self.principal,'code',q['state'][0],None),'connected')
 async def test_concurrent_callback_consumes_state_once(self):
  _,q=self.start()
  outcomes=await asyncio.gather(*(self.oauth.complete(self.principal,'code',q['state'][0],None) for _ in range(2)))
  self.assertEqual(sorted(outcomes),['connected','invalid'])
  self.assertEqual(sum(r.url.host=='github.com' for r in self.github.requests),1)
 async def test_disconnect_or_revocation_during_callback_never_stores_token(self):
  original=self.oauth._token_request
  async def revoked(settings,fields):
   tokens=await original(settings,fields)
   self.service.logout(self.service.login('member@example.com',f.PASSWORD,'c').token)
   with self.factory() as s:
    s.get(UserSession,self.principal.session_id).revoked_at=self.clock();s.commit()
   return tokens
  _,q=self.start()
  with patch.object(self.oauth,'_token_request',side_effect=revoked):
   self.assertEqual(await self.oauth.complete(self.principal,'code',q['state'][0],None),'session')
  self.assertEqual(self.count(GitHubConnection),0)
 async def test_disconnection_invalidates_inflight_oauth_callback(self):
  original=self.oauth._token_request
  async def disconnect(settings,fields):
   tokens=await original(settings,fields);self.oauth._remove(self.principal);return tokens
  _,q=self.start()
  with patch.object(self.oauth,'_token_request',side_effect=disconnect):
   self.assertEqual(await self.oauth.complete(self.principal,'code',q['state'][0],None),'invalid')
  self.assertEqual(self.count(GitHubConnection),0)
 async def test_refresh_claim_is_consumed_and_timeout_cannot_replay_it(self):
  self.github.token_response={'access_token':f.ACCESS,'expires_in':3600,'refresh_token':'ghr_synthetic_one_time_01','refresh_token_expires_in':7200}
  await self.connect();self.clock.advance(minutes=56)
  calls=[]
  async def timed_out(*args):calls.append(1);raise httpx.ReadTimeout('not logged')
  with patch.object(self.oauth,'_token_request',side_effect=timed_out):
   for _ in range(2):
    with self.assertRaises(GitHubOAuthError):await self.oauth.token_for(self.user_id)
  self.assertEqual(calls,[1]);self.assertIsNone(self.row(GitHubConnection,self.user_id).refresh_ciphertext)
 async def test_concurrent_refresh_and_disconnect_cannot_restore_a_connection(self):
  self.github.token_response={'access_token':f.ACCESS,'expires_in':3600,'refresh_token':'ghr_synthetic_one_time_01','refresh_token_expires_in':7200}
  await self.connect();self.clock.advance(minutes=56)
  original=self.oauth._token_request
  async def disconnect(settings,fields):
   tokens=await original(settings,fields);self.oauth._remove(self.principal);return tokens
  with patch.object(self.oauth,'_token_request',side_effect=disconnect),self.assertRaises(GitHubOAuthError):await self.oauth.token_for(self.user_id)
  self.assertEqual(self.count(GitHubConnection),0)
 async def test_malformed_token_metadata_never_creates_connection(self):
  for changes in [{'expires_in':-1},{'expires_in':True},{'scope':['repo']},{'token_type':'mac'},{'refresh_token':'bad\nvalue'}]:
   self.github.token_response={'access_token':f.ACCESS,**changes}
   _,q=self.start();self.assertEqual(await self.oauth.complete(self.principal,'code',q['state'][0],None),'failed')
  self.assertEqual(self.count(GitHubConnection),0)
