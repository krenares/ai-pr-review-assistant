import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { loadFrontend, renderFrontend, hookHarness, element } from './helpers/renderFrontend.mjs'
const ID='00000000-0000-0000-0000-000000000001', F='00000000-0000-0000-0000-000000000002', SECOND='00000000-0000-0000-0000-000000000003'
const SHA='a'.repeat(40), DRAFT='b'.repeat(32), LOC='c'.repeat(64), PREVIEW='d'.repeat(32), TOKEN='e'.repeat(64)
const response=(v,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}})
const settle=()=>new Promise(resolve=>setImmediate(resolve))
const prepared=()=>({draft_id:DRAFT,repository:'example/project',pr_number:42,review_id:ID,head_sha:SHA,base_sha:'f'.repeat(40),original_revision:'unknown',publication_enabled:false,publication_reason:'GitHub publication is disabled.',excluded_count:0,expires_at:'2026-11-29T23:00:00Z',warnings:['Original revision unknown.'],
 entries:[{finding_id:F,body:'[Medium] Issue\nExplanation\nRecommended fix',file_path:'app.py',historical_line:10,eligible_location_ids:[LOC]},{finding_id:SECOND,body:'General suggestion',file_path:'missing.py',historical_line:null,eligible_location_ids:[]}],locations:[{id:LOC,path:'app.py',line:10,side:'RIGHT',text:'new()'}]})
const preview=(enabled=false)=>({preview_id:PREVIEW,repository:'example/project',pr_number:42,head_sha:SHA,comments:[{finding_id:F,body:'Exact preview body',location:null}],confirmation_token:TOKEN,confirmation_phrase:`Post 1 comment to example/project#42 at ${SHA}`,publication_enabled:enabled,publication_reason:enabled?null:'GitHub publication is disabled.',expires_at:'2026-11-29T23:00:00Z'})
const button=(tree,label)=>element(tree,n=>n.type==='button' && n.props.children===label)
const input=(tree,id)=>element(tree,n=>n.props?.id===id)
async function ui(fetch,globals={}) {
 const h=hookHarness();let reviewId=ID
 const module=await loadFrontend('pages/GitHubCommentsPage.tsx',fetch,h.hooks,{'react-router':{useParams:()=>({reviewId})}},globals)
 const draw=()=>{h.reset();return module.default()}
 draw();const first=draw()
 return {h,draw,first,setId:v=>{reviewId=v}}
}
async function load(ui) {button(ui.draw(),'Prepare GitHub Comments').props.onClick();await settle();await settle();return ui.draw()}

test('preparation is explicit, defaults all findings to general and never auto-posts',async()=>{
 const calls=[],u=await ui(async(url,init)=>{calls.push([url,init]);return response(prepared())})
 assert.equal(calls.length,0);const tree=await load(u),html=renderFrontend(()=>tree)
 assert.equal(calls.length,1);assert.ok(calls[0][0].endsWith('/prepare'))
 assert.match(html,/Original review revision unknown/);assert.match(html,/Historical source line 10/)
 assert.match(html,/General comments/);assert.match(html,/No inline targets selected/)
 assert.equal(input(tree,`comment-${F}-location`).props.value,'');assert.equal(button(tree,'Preview selected comments').props.disabled,true)
 assert.equal(calls.some(([url])=>url.endsWith('/publish')),false);u.h.unmount()
})
test('editing, selecting, explicit line verification and discard preserve user control',async()=>{
 const u=await ui(async()=>response(prepared()));let tree=await load(u)
 input(tree,`comment-${F}-body`).props.onChange({target:{value:'Edited fix'}})
 let checkbox=element(u.draw(),n=>n.type==='input'&&n.props.type==='checkbox');checkbox.props.onChange({target:{checked:true}})
 tree=u.draw();assert.equal(input(tree,`comment-${F}-body`).props.value,'Edited fix')
 input(tree,`comment-${F}-location`).props.onChange({target:{value:LOC}})
 tree=u.draw();assert.equal(button(tree,'Preview selected comments').props.disabled,true)
 const checks=[]
 function walk(node){if(!node||typeof node!=='object')return;if(node.type==='input'&&node.props.type==='checkbox')checks.push(node);for(const c of [node.props?.children].flat(Infinity))walk(c)}
 walk(tree);const verify=checks.find(c=>c.props.checked===false&&c!==checkbox&&c.props.onChange.toString().includes('location_confirmed'))
 assert.ok(verify);verify.props.onChange({target:{checked:true}});tree=u.draw();assert.equal(button(tree,'Preview selected comments').props.disabled,false)
 const ownCard=element(tree,n=>n.type==='article'&&element(n,c=>c.props?.id===`comment-${F}-body`)); const discard=element(ownCard,n=>n.type==='button'&&n.props.children==='Discard suggestion');discard.props.onClick();tree=u.draw()
 assert.equal(input(tree,`comment-${F}-body`),null);assert.equal(button(tree,'Preview selected comments').props.disabled,true);u.h.unmount()
})
test('copy writes only the chosen text through the mocked clipboard; no publication',async()=>{
 const copied=[],calls=[],u=await ui(async(url)=>{calls.push(url);return response(prepared())},{navigator:{clipboard:{writeText:async v=>copied.push(v)}}})
 let tree=await load(u);element(tree,n=>n.type==='button'&&n.props.children==='Copy suggestion').props.onClick();await settle();tree=u.draw()
 assert.equal(copied[0],prepared().entries[0].body);assert.match(renderFrontend(()=>tree),/Copied to clipboard/);assert.equal(calls.length,1);u.h.unmount()
})
test('clipboard fallback is explicit and browser text is escaped',async()=>{
 const data=prepared();data.entries[0].body='<script>alert(1)</script>'
 const u=await ui(async()=>response(data));let tree=await load(u)
 element(tree,n=>n.type==='button'&&n.props.children==='Copy suggestion').props.onClick();await settle();tree=u.draw()
 const html=renderFrontend(()=>tree);assert.match(html,/Clipboard unavailable/);assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));u.h.unmount()
})
test('preview shows exact target and disabled publication; editing invalidates it',async()=>{
 const calls=[],u=await ui(async(url,init)=>{calls.push([url,init]);return response(url.endsWith('/prepare')?prepared():preview())})
 let tree=await load(u);element(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}})
 button(u.draw(),'Preview selected comments').props.onClick();await settle();await settle();tree=u.draw()
 assert.match(renderFrontend(()=>tree),/Publication preview/);assert.match(renderFrontend(()=>tree),new RegExp(SHA));assert.equal(button(tree,'Publish selected comments').props.disabled,true)
 input(tree,`comment-${F}-body`).props.onChange({target:{value:'New edit'}});tree=u.draw();assert.equal(button(tree,'Publish selected comments'),null)
 assert.equal(calls.some(([url])=>url.endsWith('/publish')),false);u.h.unmount()
})
test('enabled publication still requires exact phrase, checkbox and one explicit click',async()=>{
 const calls=[],u=await ui(async(url,init)=>{calls.push([url,init]);return response(url.endsWith('/prepare')?prepared():url.endsWith('/preview')?preview(true):{status:'completed',posted:[{finding_id:F,status:'posted',github_comment_id:1}],consumed:1,unconfirmed:0,message:'Synthetic only'})})
 let tree=await load(u);element(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}})
 button(u.draw(),'Preview selected comments').props.onClick();await settle();await settle();tree=u.draw();assert.equal(button(tree,'Publish selected comments').props.disabled,true)
 input(tree,'comment-publish-ack').props.onChange({target:{checked:true}});input(tree,'comment-publish-phrase').props.onChange({target:{value:preview().confirmation_phrase}})
 tree=u.draw();const publish=button(tree,'Publish selected comments');assert.equal(publish.props.disabled,false);publish.props.onClick();publish.props.onClick()
 await settle();await settle();tree=u.draw();assert.equal(calls.filter(([url])=>url.endsWith('/publish')).length,1);assert.equal(button(tree,'Publish selected comments').props.disabled,true);u.h.unmount()
})
test('empty, loading and failure states do not trigger writes or fabricate comments',async()=>{
 let release;const pending=new Promise(resolve=>{release=resolve}),u=await ui(async()=>pending)
 button(u.draw(),'Prepare GitHub Comments').props.onClick();assert.match(renderFrontend(()=>u.draw()),/Checking GitHub/)
 const data=prepared();data.entries=[];data.locations=[];data.draft_id=null;data.head_sha=null;data.base_sha=null;release(response(data));await settle();await settle()
 assert.match(renderFrontend(()=>u.draw()),/No saved findings/);u.h.unmount()
 const bad=await ui(async()=>response({detail:'Saved review not found.'},404));await load(bad);assert.match(renderFrontend(()=>bad.draw()),/Saved review not found/);bad.h.unmount()
})
test('stale target and API errors prevent publishing',async()=>{
 const u=await ui(async url=>response(url.endsWith('/prepare')?prepared():{...preview(),head_sha:'f'.repeat(40),confirmation_phrase:`Post 1 comment to example/project#42 at ${'f'.repeat(40)}`}))
 let tree=await load(u);element(tree,n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}});button(u.draw(),'Preview selected comments').props.onClick();await settle();await settle();tree=u.draw()
 assert.match(renderFrontend(()=>tree),/preview target changed/);assert.equal(button(tree,'Publish selected comments'),null);u.h.unmount()
})
test('API modules reject invalid IDs, unsupported confirmations and malformed drafts without fallback',async()=>{
 let calls=0;const api=await loadFrontend('api/githubComments.ts',async()=>{calls++;return response(prepared())})
 await assert.rejects(api.prepareComments('bad',new AbortController().signal),/Invalid/);assert.equal(calls,0)
 await assert.rejects(api.publishComments(ID,preview(),preview().confirmation_phrase,true,new AbortController().signal),/Explicit confirmation/);assert.equal(calls,0)
 const bad=prepared();bad.entries[0].eligible_location_ids=['1'.repeat(64)];const module=await loadFrontend('api/githubComments.ts',async()=>response(bad));await assert.rejects(module.prepareComments(ID,new AbortController().signal),/invalid comment draft/)
})


test('saved review details and shared comparison cards link to the existing comment route without preparing',async()=>{
 const data=JSON.parse(await readFile(new URL('../../docs/comparison-response.example.json',import.meta.url),'utf8'))
 const {default:Cards}=await loadFrontend('components/ComparisonResults.tsx')
 const review=data.providers.find(p=>p.status==='available').review
 for(const compact of [false,true]){
  const html=renderFrontend(Cards,{data,compact})
  assert.ok(html.includes(`/reviews/history/${review.review_id}/github-comments`));assert.match(html,/Prepare GitHub Comments/)
 }
 const h=hookHarness(),calls=[],saved={id:ID,pr_url:'https://github.com/example/project/pull/42',repository_owner:'example',repository_name:'project',pr_number:42,provider:'OpenAI',model_identifier:'historical-model',summary:'Saved synthetic review',status:'completed',input_tokens:null,output_tokens:null,files_analyzed:1,diff_characters_analyzed:10,is_partial:false,created_at:'2026-11-29T12:00:00Z',findings:[],reviewed_files:[],disclaimer:'Verify findings.'}
 const {default:Details}=await loadFrontend('pages/ReviewDetailPage.tsx',async(url,init)=>{calls.push([url,init.method]);return response(saved)},h.hooks,{'react-router':{useParams:()=>({reviewId:ID}),useSearchParams:()=>[new URLSearchParams(),()=>{}]}})
 const draw=()=>{h.reset();return Details()}
 draw();await settle();await settle();const html=renderFrontend(()=>draw())
 assert.ok(html.includes(`/reviews/history/${ID}/github-comments`));assert.equal(calls.length,1);assert.equal(calls[0][1],'GET');assert.ok(!calls[0][0].includes('/github-comments/'));h.unmount()
})
