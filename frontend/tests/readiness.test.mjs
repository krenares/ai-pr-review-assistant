import assert from 'node:assert/strict'
import test from 'node:test'
import { loadFrontend as loadBase, hookHarness, element, renderFrontend } from './helpers/renderFrontend.mjs'
import { withEstimates,preparePreview } from './helpers/reviewEstimate.mjs'
const loadFrontend=(file,fetch,...args)=>loadBase(file,fetch&&withEstimates(fetch),...args)
const response = (data, status=200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type':'application/json' } })
const defaults={openai:'gpt-6-luna',claude:'claude-haiku-5-5',gemini:'gemini-3.6-flash'}
const ready = (status='ready') => ({scope:'local_configuration_and_guard',generation_verified:false,
 providers:['openai','claude','gemini'].map(provider=>({provider,enabled:status!=='disabled',credential_present:status!=='missing_credentials',can_initiate:status==='ready',status,retry_after_seconds:status==='cooldown'?12:null}))})
const catalog=provider=>({provider,default_model:defaults[provider],status:'discovered',message:'Model metadata only.',cache_seconds:300,discovery_complete:true,discovered_count:1,pages_fetched:1,omitted_invalid_ids:0,hidden_count:0,policy_version:'review-catalog-2026-11-23',
 models:[{id:defaults[provider],availability:'listed',compatibility:'supported',reason:'Supported adapter.',selectable:true,is_default:true,recommended:true}]})
const settle=()=>new Promise(resolve=>setImmediate(resolve))
const byId=(tree,id)=>element(tree,node=>node.props?.id===id)
const button=tree=>element(tree,node=>node.type==='button'&&node.props.className?.includes('analysis-button'))
const drawFor=(h,module)=>()=>{h.reset();return module.default({url:'https://github.com/example/project/pull/1'})}

test('readiness is a no-cache read-only GET independent from model discovery',async()=>{
 const calls=[];const api=await loadFrontend('api/readiness.ts',async(...args)=>{calls.push(args);return response(ready())})
 const value=await api.fetchAnalysisReadiness(new AbortController().signal)
 assert.equal(value.generation_verified,false);assert.equal(calls.length,1)
 assert.equal(calls[0][0],'http://127.0.0.1:8000/api/analysis-readiness')
 assert.equal(calls[0][1].method,'GET');assert.equal(calls[0][1].cache,'no-store')
})
test('malformed or contradictory readiness never enables analysis',async()=>{
 for(const mutate of [d=>{d.providers[0].can_initiate=true;d.providers[0].enabled=false},d=>{d.generation_verified=true},d=>{d.providers[0].status='unknown'},d=>{d.providers.reverse()},d=>{d.providers[0].credential_present='private'},d=>{d.providers[0].retry_after_seconds=1}]){
  const data=ready();mutate(data)
  const api=await loadFrontend('api/readiness.ts',async()=>response(data))
  await assert.rejects(api.fetchAnalysisReadiness(new AbortController().signal),/readiness is unavailable/)
 }
})
test('disabled, missing credentials, busy, cooldown and invalid configuration block even with listed models',async()=>{
 for(const status of ['disabled','missing_credentials','busy','cooldown','unavailable']){
  const h=hookHarness(),calls=[]
  const module=await loadFrontend('components/ReviewAnalysis.tsx',async(url,init)=>{
   calls.push(init.method);return response(url.includes('/api/models')?catalog(new URL(url).searchParams.get('provider')):ready(status))
  },h.hooks)
  const draw=drawFor(h,module);draw();await settle();let tree=draw()
  assert.equal(byId(tree,'review-model').props.value,defaults.openai)
  assert.equal(button(tree).props.disabled,true);button(tree).props.onClick();await settle()
  assert.ok(calls.every(method=>method==='GET'))
  const html=renderFrontend(()=>tree)
  assert.match(html,/Model listings do not establish generation readiness/)
  assert.match(html,new RegExp(status.replace('_',' ')))
  h.unmount()
 }
})
test('readiness loading blocks analysis regardless of catalog availability',async()=>{
 let release;const pending=new Promise(resolve=>{release=resolve}),h=hookHarness()
 const module=await loadFrontend('components/ReviewAnalysis.tsx',async url=>url.includes('/api/models')?response(catalog('openai')):pending,h.hooks)
 const draw=drawFor(h,module);draw();await settle();let tree=draw()
 assert.equal(button(tree).props.disabled,true);assert.match(renderFrontend(()=>tree),/Checking local safeguards/)
 release(response(ready()));await settle();tree=await preparePreview(draw);assert.equal(button(tree).props.disabled,false);h.unmount()
})
test('endpoint failure and unknown readiness sanitize details and require manual refresh',async()=>{
 let fail=true;const calls=[],h=hookHarness()
 const module=await loadFrontend('components/ReviewAnalysis.tsx',async(url,init)=>{
  calls.push([url,init.method]);return url.includes('/api/models')?response(catalog('openai')):fail?response({detail:'private-server-detail'},503):response(ready())
 },h.hooks)
 const draw=drawFor(h,module);draw();await settle();let tree=draw()
 assert.equal(button(tree).props.disabled,true)
 let html=renderFrontend(()=>tree);assert.match(html,/unknown/);assert.doesNotMatch(html,/private-server-detail/)
 button(tree).props.onClick();await settle();assert.ok(calls.every(([,method])=>method==='GET'))
 fail=false;element(tree,n=>n.type==='button'&&n.props.children==='Refresh readiness').props.onClick()
 draw();await settle();tree=await preparePreview(draw);assert.equal(button(tree).props.disabled,false);h.unmount()
})
test('network or invalid readiness responses stay fail closed',async()=>{
 for(const fetch of [async()=>{throw new Error('private-network-detail')},async()=>response({})]){
  const api=await loadFrontend('api/readiness.ts',fetch)
  await assert.rejects(api.fetchAnalysisReadiness(new AbortController().signal),err=>!err.message.includes('private-'))
 }
})
test('invalid selected model cannot dispatch even when local prerequisites are ready',async()=>{
 const h=hookHarness(),calls=[]
 const module=await loadFrontend('components/ReviewAnalysis.tsx',async(url,init)=>{calls.push(init.method);return response(url.includes('/api/models')?catalog('openai'):ready())},h.hooks)
 const draw=drawFor(h,module);draw();await settle();let tree=draw()
 tree=await preparePreview(draw);assert.equal(button(tree).props.disabled,false)
 byId(tree,'review-model').props.onChange({target:{value:'unapproved-model'}});tree=draw()
 assert.equal(button(tree).props.disabled,true);button(tree).props.onClick();await settle()
 assert.ok(calls.every(method=>method==='GET'));assert.match(renderFrontend(()=>tree),/Select a supported, available model/);h.unmount()
})
test('provider switching discards stale readiness until the new snapshot is known',async()=>{
 const h=hookHarness();let release,requests=0
 const delayed=new Promise(resolve=>{release=resolve})
 const module=await loadFrontend('components/ReviewAnalysis.tsx',async url=>{
  if(url.includes('/api/models'))return response(catalog(new URL(url).searchParams.get('provider')))
  return ++requests===1?delayed:response(ready('disabled'))
 },h.hooks)
 const draw=drawFor(h,module);let tree=draw()
 byId(tree,'review-provider').props.onChange({target:{value:'claude'}})
 draw();await settle();release(response(ready()));await settle();tree=draw()
 assert.equal(byId(tree,'review-model').props.value,defaults.claude)
 assert.equal(button(tree).props.disabled,true);assert.match(renderFrontend(()=>tree),/Live analysis is disabled/);h.unmount()
})
