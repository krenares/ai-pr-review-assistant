import assert from 'node:assert/strict'
import test from 'node:test'
import {loadFrontend,hookHarness,element,renderFrontend} from './helpers/renderFrontend.mjs'
import {estimateFixture} from './helpers/reviewEstimate.mjs'
const response=(d,status=200)=>new Response(JSON.stringify(d),{status,headers:{'Content-Type':'application/json'}})
const settle=()=>new Promise(r=>setImmediate(r))
const ready=(enabled=true)=>({scope:'local_configuration_and_guard',generation_verified:false,providers:['openai','claude','gemini'].map(provider=>({provider,enabled,credential_present:true,can_initiate:enabled,status:enabled?'ready':'disabled',retry_after_seconds:null}))})
const model=p=>p==='openai'?'gpt-6-luna':p==='claude'?'claude-haiku-5-5':'gemini-3.6-flash'
const catalog=p=>({provider:p,default_model:model(p),status:'discovered',models:[{id:model(p),availability:'listed',selectable:true,is_default:true,compatibility:'supported',recommended:true,reason:'Synthetic supported model'}],message:'Metadata only',cache_seconds:300,discovery_complete:true,discovered_count:99,pages_fetched:1,omitted_invalid_ids:0,hidden_count:90,policy_version:'synthetic'})
const policy={fetch_enabled:true,static_enabled:false,ai_enabled:true,providers:['openai'],monthly_reviews:5,monthly_usd:'1.00000000',input_tokens:20000,output_tokens:1500}
const find=(t,name)=>element(t,n=>n.type==='button'&&n.props.className?.includes(name))
async function setup({enabled=true,estimate=estimateFixture(),fail=false}={}){
 const h=hookHarness(),calls=[];let attempts=0,refreshed=0
 const module=await loadFrontend('components/ReviewAnalysis.tsx',async(url,init)=>{
  calls.push([url,init])
  if(url.includes('/api/models'))return response(catalog(new URL(url).searchParams.get('provider')))
  if(url.endsWith('/api/analysis-readiness'))return response(ready(enabled))
  if(url.endsWith('/api/reviews/estimate'))return response(fail?{detail:'private response secret'}:estimate,fail?503:200)
  assert.ok(url.endsWith('/api/reviews/analyze'));attempts++
  return response({repository:'example/project',number:1,model:'gpt-6-luna',summary:'Synthetic review',findings:[],usage:{input_tokens:10,output_tokens:5,total_tokens:15},coverage:{total_files:1,analyzed_files:['app.py'],skipped_files:[],files_not_retrieved:0,diff_characters:30,partial:false,warnings:[]},disclaimer:'Verify findings'},200)
 },h.hooks)
 let current={url:'https://github.com/example/project/pull/1',policy,onReviewAttempted:()=>refreshed++}
 const draw=()=>{h.reset();return module.default(current)}
 draw();await settle();await settle()
 return {h,calls,draw,setProps:p=>{current={...current,...p}},attempts:()=>attempts,refreshed:()=>refreshed}
}
test('no preview, reservation, or AI request runs on page load; explicit preview still cannot override disabled provider',async()=>{
 const t=await setup({enabled:false,estimate:estimateFixture('openai','gpt-6-luna',{provider_enabled:false,blocking_reasons:['provider_disabled']})})
 let tree=t.draw();assert.equal(find(tree,'analysis-button').props.disabled,true);assert.ok(t.calls.every(([,i])=>i.method==='GET'))
 find(tree,'estimate-button').props.onClick();await settle();tree=t.draw()
 assert.equal(t.calls.filter(([u])=>u.endsWith('/estimate')).length,1);assert.equal(find(tree,'analysis-button').props.disabled,true)
 assert.match(renderFrontend(()=>tree),/allowance cannot enable it/)
 find(tree,'analysis-button').props.onClick();assert.equal(t.attempts(),0);t.h.unmount()
})
test('successful preview gates exactly one analysis and refreshes personal allowance after the attempt',async()=>{
 const t=await setup();let tree=t.draw();assert.equal(find(tree,'analysis-button').props.disabled,true)
 find(tree,'estimate-button').props.onClick();await settle();tree=t.draw();const analyze=find(tree,'analysis-button')
 assert.equal(analyze.props.disabled,false);analyze.props.onClick();analyze.props.onClick();await settle();await settle()
 assert.equal(t.attempts(),1);assert.equal(t.refreshed(),1);assert.equal(find(t.draw(),'analysis-button').props.disabled,true);t.h.unmount()
})
test('5,000-token allowance shows the real bound and budget without enabling analysis',async()=>{
 const t=await setup({estimate:estimateFixture('openai','gpt-6-luna',{input_allowance:5000,quota_sufficient:false,blocking_reasons:['input_limit']})})
 let tree=t.draw();find(tree,'estimate-button').props.onClick();await settle();tree=t.draw()
 const html=renderFrontend(()=>tree);assert.match(html,/10,000/);assert.match(html,/5,000-token cap/);assert.match(html,/\$0\.00325/);assert.match(html,/not a guaranteed final charge/)
 assert.equal(find(tree,'analysis-button').props.disabled,true);t.h.unmount()
})
test('expired and failed previews remain blocked and failure details are sanitized',async()=>{
 for(const options of [{estimate:estimateFixture('openai','gpt-6-luna',{valid_until:new Date(Date.now()-1000).toISOString()})},{fail:true}]){
  const t=await setup(options);find(t.draw(),'estimate-button').props.onClick();await settle();await new Promise(r=>setTimeout(r,5));let tree=t.draw()
  assert.equal(find(tree,'analysis-button').props.disabled,true);const html=renderFrontend(()=>tree);assert.doesNotMatch(html,/private response secret/);assert.match(html,/Preview expired|preview unavailable/);t.h.unmount()
 }
})
test('changing the PR invalidates a prior preview and unapproved provider choices stay disabled',async()=>{
 const t=await setup();let tree=t.draw();find(tree,'estimate-button').props.onClick();await settle();tree=t.draw();assert.equal(find(tree,'analysis-button').props.disabled,false)
 const provider=element(tree,n=>n.props?.id==='review-provider');assert.equal(element(provider,n=>n.type==='option'&&n.props.value==='claude').props.disabled,true)
 t.setProps({url:'https://github.com/example/project/pull/2'});tree=t.draw();assert.equal(find(tree,'analysis-button').props.disabled,true)
 const html=renderFrontend(()=>tree);assert.match(html,/<summary>Advanced details<\/summary>/);assert.ok(html.indexOf('<summary>Advanced details')<html.indexOf('99 discovered'));t.h.unmount()
})
test('estimate client rejects unknown accounting, contradictory permission, wrong models and malformed amounts',async()=>{
 for(const update of [{model:'wrong'},{max_reservation_usd:'NaN'},{provider_enabled:false},{pricing_hash:'x'.repeat(64)},{blocking_reasons:['unsupported']},{quota_sufficient:true,blocking_reasons:['spend_limit']},{max_reservation_usd:null}]){
  const api=await loadFrontend('api/reviewEstimate.ts',async()=>response(estimateFixture('openai','gpt-6-luna',update)))
  await assert.rejects(api.previewReview('https://github.com/example/project/pull/1','openai','gpt-6-luna',new AbortController().signal),/preview unavailable/)
 }
})
test('USD display is concise while editor retains all meaningful accounting digits',async()=>{
 const {formatUSD,editableUSD}=await loadFrontend('utils/money.ts')
 assert.equal(formatUSD('1.00000000'),'$1.00');assert.equal(formatUSD('0.00000100'),'<$0.01');assert.equal(formatUSD('0.00325000',true),'$0.00325')
 assert.equal(editableUSD('1.00000000'),'1.00');assert.equal(editableUSD('1.12345678'),'1.12345678');assert.equal(formatUSD('secret'),'Unavailable')
})
test('a valid preview that expires while displayed shows the warning and re-blocks analysis',async()=>{
 const t=await setup({estimate:estimateFixture('openai','gpt-6-luna',{valid_until:new Date(Date.now()+40).toISOString()})})
 let tree=t.draw();find(tree,'estimate-button').props.onClick();await settle();tree=t.draw()
 assert.equal(find(tree,'analysis-button').props.disabled,false);assert.doesNotMatch(renderFrontend(()=>tree),/Preview expired/)
 await new Promise(r=>setTimeout(r,80));tree=t.draw()
 assert.equal(find(tree,'analysis-button').props.disabled,true);assert.match(renderFrontend(()=>tree),/Preview expired\. Refresh it before analyzing\./)
 find(tree,'analysis-button').props.onClick();await settle();assert.equal(t.attempts(),0);t.h.unmount()
})
