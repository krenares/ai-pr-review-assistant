import assert from 'node:assert/strict'
import test from 'node:test'
import {loadFrontend,renderFrontend,hookHarness,element} from './helpers/renderFrontend.mjs'
const data={policy:{fetch_enabled:false,static_enabled:false,ai_enabled:false,providers:[],monthly_reviews:0,monthly_usd:'0',input_tokens:0,output_tokens:0},month:'2026-11',consumed_reviews:0,reserved_usd:'0',remaining_reviews:0,remaining_usd:'0'}
const response=v=>new Response(JSON.stringify(v),{headers:{'Content-Type':'application/json'}})
const settle=()=>new Promise(r=>setImmediate(r))
test('developer view fails closed, shows personal remaining quota, and never submits analysis',async()=>{
 const h=hookHarness(),calls=[]
 const {DeveloperWorkspace}=await loadFrontend('components/DeveloperAllowance.tsx',async(url,init)=>{calls.push([url,init]);return response(data)},h.hooks,{'src:auth/AuthContext.tsx':{useAuth:()=>({isAdmin:false})}})
 const draw=()=>{h.reset();return DeveloperWorkspace({action:'fetch',children:'PRIVATE-FORM'})}
 draw();await settle();const html=renderFrontend(()=>draw());assert.match(html,/0 AI reviews remaining/);assert.match(html,/not currently permitted/);assert.doesNotMatch(html,/PRIVATE-FORM/)
 assert.equal(calls.length,1);assert.equal(calls[0][1].method,'GET');assert.match(calls[0][0],/\/api\/account\/allowance$/);h.unmount()
})
test('administrator quota editor reads only on explicit load and saves through the protected API',async()=>{
 const h=hookHarness(),calls=[]
 const {PolicyEditor}=await loadFrontend('components/DeveloperAllowance.tsx',async(url,init)=>{calls.push([url,init]);return response(data)},h.hooks)
 const draw=()=>{h.reset();return PolicyEditor({userId:'00000000-0000-0000-0000-000000000001'})}
 let tree=draw();assert.equal(calls.length,0);element(tree,n=>n.type==='button').props.onClick();await settle();tree=draw()
 const checkbox=element(tree,n=>n.type==='input'&&n.props.type==='checkbox');checkbox.props.onChange({target:{checked:true}});tree=draw()
 element(tree,n=>n.type==='button'&&n.props.children==='Save permissions').props.onClick();await settle()
 assert.equal(calls.length,2);assert.equal(calls[1][1].method,'POST');assert.equal(JSON.parse(calls[1][1].body).fetch_enabled,true);assert.match(calls[1][0],/\/api\/admin\/allowances\//);h.unmount()
})
test('permission loading failure keeps developer actions unavailable',async()=>{
 const h=hookHarness()
 const {DeveloperWorkspace}=await loadFrontend('components/DeveloperAllowance.tsx',async()=>new Response('',{status:503}),h.hooks,{'src:auth/AuthContext.tsx':{useAuth:()=>({isAdmin:false})}})
 const draw=()=>{h.reset();return DeveloperWorkspace({action:'static',children:'SCAN-FORM'})};draw();await settle();const html=renderFrontend(()=>draw());assert.match(html,/Permissions are unavailable/);assert.doesNotMatch(html,/SCAN-FORM/);h.unmount()
})
