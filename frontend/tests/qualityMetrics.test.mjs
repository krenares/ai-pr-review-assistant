import assert from 'node:assert/strict'
import test from 'node:test'
import { loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'
const severity={Critical:0,High:0,Medium:0,Low:0},category={Bug:0,Security:0,Performance:0,Maintainability:0}
const change=()=>({source:'not_stored',revision:null,changed_files:null,additions:null,deletions:null,changed_lines:null,patch_coverage:'unknown',note:'Historical PR churn totals are not stored.'})
const metrics=()=>({policy:'reported-severity-v1',change:change(),review_priority:'unknown',revision_alignment:'unknown',
 missing_sources:['OpenAI','Anthropic','Gemini','Semgrep head','Semgrep baseline'],limited_sources:[],methodology:'Highest reported severity; baseline excluded. Not a calibrated score.',
 sources:['OpenAI','Anthropic','Gemini','Semgrep','Semgrep'].map((source,i)=>({source,record_id:null,revision_side:i<3?'ai_unknown':i===3?'head':'baseline',status:'missing',finding_reports:null,by_severity:null,by_category:null,coverage:'missing'}))})

test('quality metrics contract accepts missing data but rejects invented totals and malformed breakdowns',async()=>{
 const api=await loadFrontend('api/qualityMetrics.ts')
 assert.equal(api.isQualityMetrics(metrics()),true)
 for(const mutate of [d=>{d.policy='prediction-v1'},d=>{d.sources[0].finding_reports=0},d=>{d.change.changed_lines=10},d=>{d.sources.reverse()},d=>{d.review_priority='safe'}]){
  const d=metrics();mutate(d);assert.equal(api.isQualityMetrics(d),false)
 }
})
test('change metrics distinguish churn totals from missing or truncated patches',async()=>{
 const api=await loadFrontend('api/qualityMetrics.ts')
 const d={...change(),source:'github_pr_metadata',changed_files:20,additions:30,deletions:10,changed_lines:40,patch_coverage:'incomplete'}
 assert.equal(api.isChangeMetrics(d),true)
 assert.equal(api.isChangeMetrics({...d,changed_lines:39}),false)
 assert.equal(api.isChangeMetrics({...d,additions:null}),false)
 assert.equal(api.isChangeMetrics({...d,changed_files:-1}),false)
})
test('combined metrics show unknown totals and missing sources without fake zero or safety claims',async()=>{
 const {default:View}=await loadFrontend('components/QualityMetrics.tsx')
 const html=renderFrontend(View,{data:metrics()})
 assert.match(html,/Not stored/);assert.match(html,/Unknown — insufficient coverage/)
 assert.match(html,/Missing is not zero findings/);assert.match(html,/No saved result — findings unknown/)
 assert.match(html,/Semgrep categories are not stored/)
})
test('zero findings, duplicates, severity and categories retain source and baseline provenance',async()=>{
 const d=metrics();d.review_priority='Medium';d.missing_sources=['Gemini'];d.limited_sources=['Anthropic']
 for(const [i,total] of [[0,2],[1,0],[3,0],[4,1]]){
  d.sources[i]={...d.sources[i],status:'available',record_id:`synthetic-${i}`,finding_reports:total,coverage:i===1?'incomplete':'reported_scope',
   by_severity:{...severity,Medium:total},by_category:i<3?{...category,Bug:total}:null}
 }
 const {isQualityMetrics}=await loadFrontend('api/qualityMetrics.ts');assert.equal(isQualityMetrics(d),true)
 const {default:View}=await loadFrontend('components/QualityMetrics.tsx');const html=renderFrontend(View,{data:d})
 for(const text of ['OpenAI','Anthropic','Semgrep','baseline','2 finding reports','0 finding reports','Bug: 2','Medium: 2','Incomplete or unknown coverage']) assert.ok(html.includes(text))
 assert.match(html,/not added into a unique-defect total/)
})
test('review breakdown keeps duplicate reports and partial zero findings honest',async()=>{
 const {default:View}=await loadFrontend('components/FindingSummary.tsx')
 const html=renderFrontend(View,{findings:[{severity:'High',category:'Security'},{severity:'High',category:'Security'}],partial:false})
 assert.match(html,/High: 2/);assert.match(html,/Security: 2/);assert.match(html,/not unique defects/)
 const empty=renderFrontend(View,{findings:[],partial:true})
 assert.match(empty,/breakdown \(0\)/);assert.match(empty,/Coverage is incomplete/);assert.match(empty,/do not establish safety/)
})
test('explorer validates optional additive metrics while preserving older responses',async()=>{
 const old={repository:'example/project',number:1}
 const api=await loadFrontend('api/pullRequests.ts',async()=>new Response(JSON.stringify(old),{status:200}))
 assert.equal((await api.fetchPullRequest('https://github.com/example/project/pull/1',new AbortController().signal)).number,1)
 const bad=await loadFrontend('api/pullRequests.ts',async()=>new Response(JSON.stringify({...old,change_metrics:{...change(),changed_lines:9}}),{status:200}))
 await assert.rejects(bad.fetchPullRequest('https://github.com/example/project/pull/1',new AbortController().signal),/invalid change metrics/)
})
