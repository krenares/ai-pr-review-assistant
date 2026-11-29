"""Synthetic comments only: no real GitHub writes, AI calls or database access."""
import asyncio
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID
import httpx
import main
from github_comment_gateway import CommentGitHub, CommentError, changed_locations
from github_comments import CommentService, PublicationSettings, PublicationLedger, PreviewInput, PublishInput, marker, get_comment_service
from review_persistence_service import get_review_store
from persistence_schemas import StoredReview
from auth_support import sign_in

ID='00000000-0000-0000-0000-000000000001'
FIND='00000000-0000-0000-0000-000000000002'
PATCH='@@ -10,2 +10,2 @@\n-old()\n+new()\n context'
HEAD='a'*40;BASE='b'*40

def review(findings=True):
 return StoredReview(id=ID,pr_url='https://github.com/example/project/pull/42',repository_owner='example',repository_name='project',pr_number=42,provider='OpenAI',model_identifier='synthetic-model',summary='Synthetic',status='completed',input_tokens=None,output_tokens=None,files_analyzed=1,diff_characters_analyzed=len(PATCH),is_partial=True,created_at=datetime.now(timezone.utc),findings=[dict(id=FIND,file_path='app.py',severity='Medium',category='Bug',title='Validate input',explanation='Null input fails.',recommendation='Restore validation.',line_number=10)] if findings else [],reviewed_files=[])

def target():
 return dict(repository='example/project',pr_number=42,head_sha=HEAD,base_sha=BASE,changed_files=1,permissions={'push':True},files=[dict(path='app.py',previous_path=None,patch_sha256='c'*64)],locations=changed_locations('app.py',PATCH,HEAD),warnings=[])
class FakeGitHub:
 def __init__(self,state):self.state=state
 async def metadata(self,*args):
  value=copy.deepcopy(self.state.target)
  if self.state.drift:value['head_sha']='d'*40
  return value
 async def snapshot(self,*args):self.state.reads+=1;return await self.metadata()
 same=staticmethod(CommentGitHub.same)
 async def existing_comments(self,*args):return copy.deepcopy(self.state.comments)
 async def post_comment(self,target,comment):
  self.state.posts.append(copy.deepcopy(comment))
  if self.state.fail:raise CommentError(502,'Synthetic uncertain delivery.')
  self.state.comments.append({'body':comment['body']});return len(self.state.posts)

def service(home,enabled=False):
 state=SimpleNamespace(target=target(),drift=False,comments=[],posts=[],reads=0,fail=False)
 settings=PublicationSettings(enabled,'github_pat_synthetic-only-never-real',True,('example/project',))
 clock=[100.0]
 api=CommentService(lambda _:FakeGitHub(state),lambda:settings,PublicationLedger(Path(home)/'private'/'ledger'),lambda:clock[0])
 return api,state,clock
async def prepared(api,location=None,confirmed=False,body='Edited safe comment'):
 draft=await api.prepare(review())
 data=PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=FIND,body=body,location_id=location,location_confirmed=confirmed)])
 preview=await api.preview(UUID(ID),data)
 return draft,preview
async def publish(api,preview,**changes):
 data=dict(preview_id=preview['preview_id'],confirmation=preview['confirmation_phrase'],acknowledged=True);data.update(changes)
 return await api.publish(UUID(ID),PublishInput(**data),'http://127.0.0.1:5173',preview['confirmation_token'])

class LocationTests(unittest.TestCase):
 def test_added_removed_source_lines_and_no_inferred_locations(self):
  lines=changed_locations('app.py',PATCH,HEAD)
  self.assertEqual([(l['line'],l['side']) for l in lines],[(10,'LEFT'),(10,'RIGHT')])
  self.assertNotEqual(lines[0]['id'],lines[1]['id'])
 def test_incomplete_overlapping_and_malformed_patches_offer_no_targets(self):
  for patch in (None,'not a diff',PATCH[:-8],PATCH+'\n'+PATCH,'@@ -1,1 +1,2 @@\n-old\n+new'):
   with self.subTest(patch=patch):self.assertEqual(changed_locations('app.py',patch,HEAD),[])
  self.assertEqual(changed_locations('../private.py',PATCH,HEAD),[])
 def test_sensitive_lines_are_not_returned_to_browser(self):
  data='@@ -1 +1 @@\n-old\n+password = "synthetic-placeholder-value"'
  lines=changed_locations('app.py',data,HEAD)
  self.assertEqual(len(lines),1);self.assertEqual(lines[0]['side'],'LEFT')

class ServiceTests(unittest.IsolatedAsyncioTestCase):
 async def test_prepare_is_read_only_and_never_reuses_historical_line(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);draft=await api.prepare(review())
   self.assertEqual(draft['original_revision'],'unknown');self.assertFalse(draft['publication_enabled'])
   self.assertEqual(draft['entries'][0]['historical_line'],10)
   self.assertIn('Medium',draft['entries'][0]['body']);self.assertIn('Restore validation.',draft['entries'][0]['body'])
   self.assertNotIn('location_id',draft['entries'][0]);self.assertFalse(state.posts);self.assertFalse(api.ledger.path.exists())
 async def test_zero_findings_does_not_even_fetch_github(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);draft=await api.prepare(review(False))
   self.assertIsNone(draft['draft_id']);self.assertFalse(draft['entries']);self.assertEqual(state.reads,0)
 async def test_general_comment_for_null_missing_or_unavailable_file(self):
  for path,line in [('app.py',None),('missing.py',10)]:
   with tempfile.TemporaryDirectory() as tmp:
    api,state,_=service(tmp);r=review();r.findings[0].file_path=path;r.findings[0].line_number=line
    draft=await api.prepare(r);data=PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=FIND,body='Safe comment')]);p=await api.preview(UUID(ID),data)
    self.assertIsNone(p['comments'][0]['location']);self.assertFalse(state.posts)
 async def test_inline_requires_valid_current_location_and_human_verification(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);loc=state.target['locations'][1]['id']
   with self.assertRaises(CommentError):await prepared(api,loc,False)
   with self.assertRaises(CommentError):await prepared(api,'f'*64,True)
   _,p=await prepared(api,loc,True);self.assertEqual(p['comments'][0]['location'],dict(path='app.py',line=10,side='RIGHT'))
 async def test_rename_mapping_is_explicit_not_an_automatic_relocation(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);state.target['files'][0].update(path='renamed.py',previous_path='app.py');state.target['locations']=changed_locations('renamed.py',PATCH,HEAD)
   draft=await api.prepare(review());self.assertEqual(len(draft['entries'][0]['eligible_location_ids']),2)
   _,p=await prepared(api);self.assertIsNone(p['comments'][0]['location'])
 async def test_stale_preview_and_expired_or_wrong_review_drafts_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,clock=service(tmp);draft=await api.prepare(review());data=PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=FIND,body='Safe')])
   state.drift=True
   with self.assertRaises(CommentError):await api.preview(UUID(ID),data)
   state.drift=False;clock[0]+=901
   with self.assertRaises(CommentError):await api.preview(UUID(ID),data)
 async def test_disabled_configuration_never_posts_or_creates_ledger(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);_,p=await prepared(api)
   with self.assertRaises(CommentError):await publish(api,p)
   self.assertFalse(state.posts);self.assertFalse(api.ledger.path.exists())
 async def test_explicit_confirmation_origin_and_permissions_required(self):
  for change in ('phrase','ack','origin','token','role','allowlist'):
   with self.subTest(change=change),tempfile.TemporaryDirectory() as tmp:
    api,state,_=service(tmp,True);_,p=await prepared(api)
    if change=='role':state.target['permissions']={'pull':True}
    if change=='allowlist':api.settings=lambda:PublicationSettings(True,'github_pat_synthetic-only-never-real',True,())
    data=PublishInput(preview_id=p['preview_id'],confirmation='wrong' if change=='phrase' else p['confirmation_phrase'],acknowledged=change!='ack')
    with self.assertRaises(CommentError):await api.publish(UUID(ID),data,'https://untrusted.example' if change=='origin' else 'http://127.0.0.1:5173','wrong' if change=='token' else p['confirmation_token'])
    self.assertFalse(state.posts)
 async def test_duplicates_found_in_github_block_before_any_claim(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api);state.comments=[{'body':marker(FIND)}]
   with self.assertRaises(CommentError):await publish(api,p)
   self.assertFalse(state.posts);self.assertEqual(len(list(api.ledger.path.glob('claim-*'))),0)
 async def test_successful_mocked_publication_is_one_shot_and_no_review_submission(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api);result=await publish(api,p)
   self.assertEqual(result['status'],'completed');self.assertEqual(len(state.posts),1)
   with self.assertRaises(CommentError):await publish(api,p)
   self.assertEqual(len(state.posts),1)
 async def test_uncertain_delivery_claim_survives_restart_and_body_edits(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api);state.fail=True
   result=await publish(api,p);self.assertEqual(result['status'],'halted_delivery_may_be_uncertain');self.assertEqual(result['unconfirmed'],1)
   other,newstate,_=service(tmp,True);_,new=await prepared(other,body='Edited after uncertainty')
   with self.assertRaises(CommentError):await publish(other,new)
   self.assertFalse(newstate.posts)
 async def test_ledger_lock_tampering_and_partial_files_fail_closed(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api)
   with api.ledger.locked():
    with self.assertRaises(CommentError):await publish(api,p)
   (api.ledger.path/'.pending-interrupted').write_text('synthetic')
   with self.assertRaises(CommentError):await publish(api,p)
   self.assertFalse(state.posts)

class TransportTests(unittest.IsolatedAsyncioTestCase):
 async def test_current_inline_and_general_api_payloads_never_submit_review(self):
  calls=[]
  def respond(req):
   body=json.loads(req.content);calls.append((req.url.path,body));return httpx.Response(201,json={'id':1,'body':body['body'],'html_url':'https://github.com/example/project/pull/42#discussion_r1',**{k:body[k] for k in ('commit_id','path','line','side') if k in body}})
  gateway=CommentGitHub('synthetic',httpx.MockTransport(respond));t=target()
  await gateway.post_comment(t,dict(body='Synthetic',location={'path':'app.py','line':10,'side':'LEFT'}))
  await gateway.post_comment(t,dict(body='Synthetic',location=None))
  self.assertEqual(calls[0],('/repos/example/project/pulls/42/comments',dict(body='Synthetic',commit_id=HEAD,path='app.py',line=10,side='LEFT')))
  self.assertEqual(calls[1][0],'/repos/example/project/issues/42/comments');self.assertTrue(all('position' not in b and 'event' not in b for _,b in calls))
 async def test_api_failure_diagnostics_are_sanitized_and_never_retried(self):
  calls=[]
  def respond(req):calls.append(1);return httpx.Response(503,json={'message':'private-upstream-body'})
  with self.assertRaises(CommentError) as e:await CommentGitHub(None,httpx.MockTransport(respond)).request('GET','/repos/example/project')
  self.assertNotIn('private-upstream',str(e.exception));self.assertEqual(len(calls),1)

class RouteTests(unittest.IsolatedAsyncioTestCase):
 async def test_prepare_and_preview_read_only_routes_and_disabled_publish(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);store=Mock();store.get.return_value=review()
   main.app.dependency_overrides[get_comment_service]=lambda:api;main.app.dependency_overrides[get_review_store]=lambda:store
   try:
    sign_in(self)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
     prefix=f'/api/reviews/{ID}/github-comments'
     r=await client.post(prefix+'/prepare',json={});self.assertEqual(r.status_code,200);draft=r.json()
     r=await client.post(prefix+'/preview',json={'draft_id':draft['draft_id'],'selections':[{'finding_id':FIND,'body':'Synthetic comment'}]});self.assertEqual(r.status_code,200);p=r.json()
     r=await client.post(prefix+'/publish',json={'preview_id':p['preview_id'],'confirmation':p['confirmation_phrase'],'acknowledged':True});self.assertEqual(r.status_code,403)
     r=await client.post(prefix+'/preview',json={'draft_id':draft['draft_id'],'selections':[{'finding_id':FIND,'body':'sensitive-marker','unknown':'private-field'}]});self.assertEqual(r.status_code,422);self.assertNotIn('private-field',r.text)
     store.get.return_value=None;r=await client.post(prefix+'/prepare',json={});self.assertEqual(r.status_code,404)
    self.assertFalse(state.posts);self.assertFalse(api.ledger.path.exists())
   finally:main.app.dependency_overrides.clear()

class AdditionalSafetyTests(unittest.IsolatedAsyncioTestCase):
 async def test_stale_head_after_preview_and_expiry_never_dispatch(self):
  for expired in (False,True):
   with tempfile.TemporaryDirectory() as tmp:
    api,state,clock=service(tmp,True);_,p=await prepared(api)
    if expired:clock[0]+=301
    else:state.drift=True
    with self.assertRaises(CommentError):await publish(api,p)
    self.assertFalse(state.posts);self.assertFalse(list(api.ledger.path.glob('claim-*')))
 async def test_malformed_or_missing_confirmation_never_dispatches(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api)
   value=PublishInput(preview_id=p['preview_id'],confirmation=p['confirmation_phrase'],acknowledged=True)
   for token in (None,'é','x'*65):
    with self.assertRaises(CommentError):await api.publish(UUID(ID),value,'http://127.0.0.1:5173',token)
   self.assertFalse(state.posts)
 async def test_concurrent_clicks_dispatch_once(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api);entered=asyncio.Event();release=asyncio.Event()
   class Paused(FakeGitHub):
    async def post_comment(self,target,comment):entered.set();await release.wait();return await super().post_comment(target,comment)
   api.gateway_factory=lambda _:Paused(state)
   first=asyncio.create_task(publish(api,p));await entered.wait()
   try:
    with self.assertRaises(CommentError):await publish(api,p)
   finally:release.set()
   self.assertEqual((await first)['status'],'completed');self.assertEqual(len(state.posts),1)
 async def test_claim_hash_tampering_is_not_silently_repaired(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);_,p=await prepared(api);await publish(api,p)
   claim=next(api.ledger.path.glob('claim-*'));data=json.loads(claim.read_text());data['payload']['entries'][0]['body_sha256']='0'*64;claim.write_text(json.dumps(data))
   other,newstate,_=service(tmp,True);_,fresh=await prepared(other,body='Edited body')
   with self.assertRaises(CommentError):await publish(other,fresh)
   self.assertFalse(newstate.posts)
 async def test_failure_after_one_comment_stops_batch_and_consumes_all_selections(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp,True);r=review();second=r.findings[0].model_copy(update={'id':UUID('00000000-0000-0000-0000-000000000003'),'title':'Second issue'});r.findings.append(second)
   draft=await api.prepare(r);p=await api.preview(UUID(ID),PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=str(f.id),body=f.title) for f in r.findings]))
   class FailSecond(FakeGitHub):
    async def post_comment(self,target,comment):
     if self.state.posts:self.state.fail=True
     return await super().post_comment(target,comment)
   api.gateway_factory=lambda _:FailSecond(state)
   result=await publish(api,p)
   self.assertEqual(result['status'],'halted_delivery_may_be_uncertain');self.assertEqual(result['failure_stage'],'posting_comment')
   self.assertEqual(len(result['posted']),1);self.assertEqual(result['consumed'],2);self.assertEqual(len(state.posts),2)
   with api.ledger.locked():self.assertEqual(len(api.ledger.consumed()),2)
 async def test_bad_or_secret_body_wrong_review_and_unknown_finding_are_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   api,state,_=service(tmp);draft=await api.prepare(review())
   for finding,body in ((FIND,"password = 'synthetic-sensitive-placeholder'"),('00000000-0000-0000-0000-000000000009','Safe'),(FIND,'<!-- capstone-finding:forged -->')):
    with self.assertRaises(CommentError):await api.preview(UUID(ID),PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=finding,body=body)]))
   with self.assertRaises(CommentError):await api.preview(UUID('00000000-0000-0000-0000-000000000009'),PreviewInput(draft_id=draft['draft_id'],selections=[dict(finding_id=FIND,body='Safe')]))
   self.assertFalse(state.posts)
 async def test_readonly_gateway_metadata_files_pagination_and_stale_revisions(self):
  requests=[]
  def respond(req):
   requests.append(req.url.path)
   if req.url.path.endswith('/pulls/42/files'):
    return httpx.Response(200,json=[dict(filename='app.py',status='modified',patch=PATCH)])
   if req.url.path.endswith('/pulls/42'):
    return httpx.Response(200,json=dict(number=42,state='open',merged=False,changed_files=1,head={'sha':HEAD},base={'sha':BASE,'repo':{'full_name':'example/project'}}))
   return httpx.Response(200,json=dict(full_name='example/project',private=False,archived=False,permissions={'push':True}))
  gateway=CommentGitHub(None,httpx.MockTransport(respond));snapshot=await gateway.snapshot('example/project',42)
  self.assertEqual(snapshot['head_sha'],HEAD);self.assertEqual(len(snapshot['locations']),2);self.assertEqual(len(requests),5)
 async def test_duplicate_listing_pagination_is_complete_or_fail_closed(self):
  calls=[]
  def respond(req):
   calls.append(req)
   return httpx.Response(200,json=[{'body':'Synthetic'}],headers={'Link':'<https://api.github.com/unused>; rel="next"'})
  with self.assertRaises(CommentError):await CommentGitHub(None,httpx.MockTransport(respond)).existing_comments('example/project',42)
  self.assertEqual(len(calls),3);self.assertTrue(all(req.method=='GET' and req.url.host=='api.github.com' for req in calls))
 async def test_wrong_inline_acknowledgement_is_uncertain_and_never_retried(self):
  calls=[]
  def respond(req):
   calls.append(req);body=json.loads(req.content)
   return httpx.Response(201,json=dict(id=1,body=body['body'],html_url='https://github.com/example/project/pull/42#discussion_r1',commit_id=HEAD,path='wrong.py',line=10,side='RIGHT'))
  with self.assertRaises(CommentError):await CommentGitHub('synthetic',httpx.MockTransport(respond)).post_comment(target(),dict(body='Synthetic',location=dict(path='app.py',line=10,side='RIGHT')))
  self.assertEqual(len(calls),1)
 async def test_private_closed_and_renamed_repository_metadata_stop_reads(self):
  for kind in ('private','closed','identity'):
   def respond(req):
    if req.url.path.endswith('/pulls/42'):
     return httpx.Response(200,json=dict(number=42,state='closed' if kind=='closed' else 'open',merged=False,changed_files=1,head={'sha':HEAD},base={'sha':BASE,'repo':{'full_name':'example/project'}}))
    return httpx.Response(200,json=dict(full_name='other/project' if kind=='identity' else 'example/project',private=kind=='private',archived=False,permissions={}))
   with self.assertRaises(CommentError):await CommentGitHub(None,httpx.MockTransport(respond)).metadata('example/project',42)
