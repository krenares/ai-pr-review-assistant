import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { loadFrontend, renderFrontend, hookHarness, element, signedInAuth } from './helpers/renderFrontend.mjs'

test('review status uses observed severity and complete evidence, never an invented score', async () => {
  const { reviewStatus } = await loadFrontend('components/ReviewStatus.tsx')
  for (const [severities, tone, label] of [[[], 'success', 'No issues found'], [['Low'], 'low', 'Minor findings'], [['Medium'], 'warning', 'Review advised'], [['High'], 'danger', 'Action needed'], [['Critical','Low'], 'danger', 'Action needed']]) {
    const result = reviewStatus(severities, 'complete', true)
    assert.equal(result.tone, tone); assert.equal(result.label, label)
  }
  for (const coverage of ['partial','unknown']) for (const findings of [[],['High'],['Medium']]) {
    assert.equal(reviewStatus(findings, coverage, true).tone, 'neutral')
    assert.equal(reviewStatus(findings, coverage, true).label, 'Incomplete / Unknown')
  }
  assert.equal(reviewStatus([], 'complete', false).tone, 'neutral')
  for (const unknown of [null, 'Unclassified', 'high']) assert.equal(reviewStatus([unknown], 'complete').tone, 'neutral')
})

test('severity summary preserves duplicate report counts and exposes a next action and text labels', async () => {
  const { default: View } = await loadFrontend('components/ReviewStatus.tsx')
  const html = renderFrontend(View, {severities:['High','High','Medium'],coverage:'complete',scope:'AI review'})
  assert.match(html,/Action needed/); assert.match(html,/3 findings/);assert.match(html,/Investigate high-priority findings/)
  assert.match(html,/aria-label="Severity distribution"/);assert.match(html,/High/);assert.doesNotMatch(html,/unique defect|safe to merge|approved for merg/i)
  const unavailable = renderFrontend(View,{severities:[],coverage:'unknown',completed:false})
  assert.match(unavailable,/Unassessed/);assert.doesNotMatch(unavailable,/0 findings|Severity distribution|No issues found/)
  const zero = renderFrontend(View,{severities:[],coverage:'partial'})
  assert.match(zero,/Incomplete \/ Unknown/);assert.doesNotMatch(zero,/No issues found/)
})

test('historical and Partial reviews cannot receive a green zero-finding summary',async()=>{
  const {default:Summary}=await loadFrontend('components/FindingSummary.tsx')
  for(const partial of [false,true]){
    const html=renderFrontend(Summary,{findings:[],partial})
    assert.match(html,/Incomplete \/ Unknown/);assert.doesNotMatch(html,/review-signal--success/)
  }
  const known=renderFrontend(Summary,{findings:[],partial:false,coverage:'complete'})
  assert.match(known,/No issues found/);assert.match(known,/not a merge approval/)
})

test('finding titles, severity and locations remain scannable with explanation and fix in a native disclosure',async()=>{
  const {default:Card}=await loadFrontend('components/FindingCard.tsx')
  const tree=Card({severity:'Medium',title:'Validate input',path:'src/review.ts',location:'Source location unavailable',category:'Bug',explanation:'A null input fails.',fix:'Restore the check.'})
  const summary=element(tree,n=>n.type==='summary')
  const html=renderFrontend(()=>summary)
  assert.match(html,/Validate input/);assert.match(html,/src\/review.ts/);assert.match(html,/Source location unavailable/)
  assert.doesNotMatch(html,/A null input fails|Restore the check/)
  assert.equal(element(tree,n=>n.type==='details').props.open,undefined)
  const full=renderFrontend(()=>tree);assert.match(full,/A null input fails/);assert.match(full,/Restore the check/)
})

test('all workflow routes retain the professional shell without project-progress or connection badges',async()=>{
  const {default:App}=await loadFrontend('App.tsx')
  const id='00000000-0000-0000-0000-000000000001'
  for(const route of ['/dashboard','/reviews/new','/reviews/history',`/reviews/history/${id}`,'/comparison','/static-analysis','/static-analysis/history',`/static-analysis/history/${id}`,'/quality-assessment',`/reviews/history/${id}/github-comments`,'/settings']){
    const html=renderFrontend(App,{},route)
    assert.match(html,/PR Review Assistant/);assert.match(html,/Skip to main content/);assert.match(html,/class="theme-toggle" aria-label="Appearance: System"[^>]*aria-haspopup="menu" aria-expanded="false"/)
    assert.doesNotMatch(html,/master[’']s capstone|milestone|incremental MVP|Capstone workspace|Backend Connected|PR \/ Quality/i)
  }
  assert.doesNotMatch(renderFrontend(App,{},'/dashboard'),/Workspace connection|backend-status/)
})

test('appearance dropdown shows the current mode icon, lists every mode and persists the choice locally',async()=>{
  const trigger=tree=>element(tree,n=>n.type==='button'&&n.props['aria-haspopup']==='menu')
  const item=(tree,value)=>element(tree,n=>n.props?.role==='menuitemradio'&&n.props['data-theme-choice']===value)
  for(const [saved,current,choice] of [['dark','dark','light'],['light','light','system'],['untrusted-value','system','dark'],[null,'system','light']]){
    const h=hookHarness(),writes=[],document={documentElement:{dataset:{}}}
    const {default:Theme}=await loadFrontend('components/ThemeControl.tsx',()=>assert.fail('No network'),h.hooks,{}, {document,window:{localStorage:{getItem:()=>saved,setItem:(k,v)=>writes.push([k,v])}}})
    const draw=()=>{h.reset();return Theme()};draw();let tree=draw()
    assert.equal(trigger(tree).props['data-theme-choice'],current);assert.equal(trigger(tree).props['aria-expanded'],false)
    assert.equal(element(tree,n=>n.props?.role==='menu'),null);assert.equal(element(tree,n=>n.type==='select'),null)
    trigger(tree).props.onClick();tree=draw()
    assert.equal(trigger(tree).props['aria-expanded'],true)
    for(const value of ['system','light','dark']) assert.equal(item(tree,value).props['aria-checked'],value===current)
    assert.match(renderFrontend(()=>tree),/role="menu"[^>]*aria-label="Appearance"[^]*System[^]*Light[^]*Dark/)
    item(tree,choice).props.onClick();tree=draw()
    assert.equal(document.documentElement.dataset.theme,choice);assert.deepEqual(writes,[['pr-review-theme',choice]])
    assert.equal(trigger(tree).props['data-theme-choice'],choice);assert.equal(element(tree,n=>n.props?.role==='menu'),null);h.unmount()
  }
  const h=hookHarness(),document={documentElement:{dataset:{}}}
  const {default:Theme}=await loadFrontend('components/ThemeControl.tsx',()=>assert.fail('No network'),h.hooks,{}, {document,window:{localStorage:{getItem:()=>{throw Error()},setItem:()=>{throw Error()}}}})
  const draw=()=>{h.reset();return Theme()};draw();let tree=draw()
  trigger(tree).props.onClick();tree=draw();item(tree,'dark').props.onClick();draw();assert.equal(document.documentElement.dataset.theme,'dark');h.unmount()
})

test('light and dark design tokens maintain readable text and severity contrast',async()=>{
  const css=await readFile(new URL('../src/index.css',import.meta.url),'utf8')
  const luminance=hex=>{const rgb=hex.slice(1).match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722}
  const contrast=(a,b)=>{a=luminance(a);b=luminance(b);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)}
  const blocks=[css.match(/:root \{([\s\S]*?)\}/)[1],css.match(/:root\[data-theme="dark"\] \{([^}]+)\}/)[1]]
  for(const block of blocks){
    const vars=Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\b/g)].map(m=>[m[1],m[2]]))
    for(const [fg,bg] of [['text','bg'],['text','surface'],['muted','surface'],['success','success-bg'],['warning','warning-bg'],['danger','danger-bg'],['low','low-bg']]) assert.ok(contrast(vars[fg],vars[bg])>=4.5,`${fg}/${bg} contrast`)
  }
  assert.match(css,/prefers-color-scheme: dark/);assert.match(css,/prefers-reduced-motion:reduce/)
  const layout=await readFile(new URL('../src/dashboard.css',import.meta.url),'utf8')
  assert.match(layout,/@media \(max-width:650px\)/);assert.match(layout,/minmax\(0,1fr\)/)
})

test('Semgrep separates head and baseline status and never marks skipped or missing coverage green',async()=>{
  const {default:View}=await loadFrontend('components/StaticAnalysisResults.tsx')
  const sha='a'.repeat(40),base='b'.repeat(40)
  const result={scan_id:'00000000-0000-0000-0000-000000000001',duration_ms:10,started_at:null,completed_at:null,repository:'example/project',pr_number:1,head_repository:'example/project',head_sha:sha,base_sha:base,baseline_sha:base,baseline_status:'available',engine:'Semgrep CE',engine_version:'synthetic',rules_version:'synthetic',rules_sha256:'c'.repeat(64),status:'completed',changed_files:1,files_not_retrieved:0,warnings:[],disclaimer:'Check coverage.',findings:[],baseline_findings:[],files:['head','baseline'].map(side=>({file_path:'a.py',revision_side:side,analysis_revision:side==='head'?sha:base,status:'analyzed',language:'Python',change_status:'modified'}))}
  const signals=tree=>{const values=[];function walk(node){if(!node||typeof node!=='object')return;if(node.props?.scope?.startsWith('Semgrep')) values.push(node.props);for(const c of [node.props?.children].flat(Infinity))walk(c)}walk(tree);return values}
  const top=View({result});const head=signals(top).find(v=>v.scope==='Semgrep · Head');assert.equal(head.coverage,'complete')
  let html=renderFrontend(View,{result});assert.match(html,/Semgrep · Head/);assert.match(html,/Semgrep · Baseline/);assert.equal((html.match(/review-signal--success/g)||[]).length,2)
  for(const mutate of [x=>{x.files=[]},x=>{x.files[0].status='skipped'},x=>{x.status='partial'},x=>{x.files_not_retrieved=1},x=>{x.warnings=['Coverage unknown']},x=>{x.files[0].analysis_revision=null},x=>{x.files.push({...x.files[0]});x.changed_files=2}]){
    const copy=structuredClone(result);mutate(copy);const properties=signals(View({result:copy})).find(v=>v.scope==='Semgrep · Head');assert.notEqual(properties.coverage,'complete')
  }
  const finding={file_path:'a.py',rule_id:'test.rule',severity:'High',original_severity:'WARNING',message:'Synthetic rule evidence',start_line:1,start_column:1,end_line:1,end_column:2,coverage_status:'complete_file',analysis_revision:base}
  result.baseline_findings=[finding];html=renderFrontend(View,{result});assert.equal((html.match(/review-signal--danger/g)||[]).length,1);assert.equal((html.match(/review-signal--success/g)||[]).length,1)
})

test('findings are ordered most severe first for display without dropping or reordering equal severities',async()=>{
  const {sortBySeverity}=await loadFrontend('components/ReviewStatus.tsx')
  const items=[{id:1,severity:'Low'},{id:2,severity:'Medium'},{id:3,severity:null},{id:4,severity:'Critical'},{id:5,severity:'Medium'},{id:6,severity:'High'}]
  assert.deepEqual(sortBySeverity(items).map(i=>i.id),[4,6,2,5,1,3])
  assert.deepEqual(items.map(i=>i.id),[1,2,3,4,5,6])
})

test('finding cards carry a severity tone for color coding, with unknown severities kept neutral',async()=>{
  const {default:Card}=await loadFrontend('components/FindingCard.tsx')
  for(const [severity,tone] of [['Critical','critical'],['High','high'],['Medium','medium'],['Low','low'],[null,'unknown'],['high','unknown']]){
    const html=renderFrontend(()=>Card({severity,title:'T',path:'a.py',location:'Source line 1',explanation:'E'}))
    assert.match(html,new RegExp(`class="finding-card finding-card--${tone}"`))
  }
})

test('navigation is grouped by workflow and the shell shows one visible page title without slogans',async()=>{
  const {navigation}=await loadFrontend('navigation.ts')
  assert.deepEqual([...new Set(navigation.map(i=>i.group))],['Overview','Reviews','Analysis','Workspace'])
  const {default:App}=await loadFrontend('App.tsx',undefined,null,{'src:auth/AuthContext.tsx':signedInAuth('user')})
  const html=renderFrontend(App,{},'/comparison')
  assert.match(html,/<p class="nav-label sidebar-label">Analysis<\/p>/)
  assert.match(html,/<p class="application-name">Analysis<\/p><h1[^>]*>AI Comparison<\/h1>/)
  assert.doesNotMatch(html,/Administration|My Workspace/)
  assert.match(html,/<h2 id="comparison-title" class="sr-only">AI Model Comparison<\/h2>/)
  assert.doesNotMatch(html,/Your code\. Your decision|Better context|Thoughtful code reviews|benchmark results/)
  assert.doesNotMatch(renderFrontend(App,{},'/reviews/new'),/topbar-new/)
})
