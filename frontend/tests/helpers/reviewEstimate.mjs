import { element } from './renderFrontend.mjs'
export function estimateFixture(provider='openai',model='gpt-6-luna',extra={}) {
 const now=Date.now()
 return {repository:'example/project',number:1,provider,model,estimate_kind:'conservative_reservation_not_final_charge',max_reservation_usd:'0.00325000',input_token_bound:10000,input_allowance:20000,output_token_cap:1500,quota_sufficient:true,blocking_reasons:[],provider_enabled:true,planned_files:1,partial:false,pricing_checked_at:new Date(now-1000).toISOString(),pricing_expires_at:new Date(now+3600000).toISOString(),pricing_hash:'a'.repeat(64),valid_until:new Date(now+60000).toISOString(),...extra}
}
/** Other suites explicitly satisfy the preview gate using a synthetic read-only result. */
export const withEstimates=fetch=>async(url,init)=>{
 if(url.endsWith('/api/reviews/estimate')){const b=JSON.parse(init.body);return new Response(JSON.stringify(estimateFixture(b.provider,b.model)),{headers:{'Content-Type':'application/json'}})}
 return fetch(url,init)
}
export async function preparePreview(draw){
 let tree=draw();const button=element(tree,n=>n.type==='button'&&n.props.className?.includes('estimate-button'))
 if(!button||button.props.disabled)throw new Error('Preview must be explicitly available')
 button.props.onClick();await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));return draw()
}
