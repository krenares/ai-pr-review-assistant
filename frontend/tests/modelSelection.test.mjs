import assert from 'node:assert/strict'
import test from 'node:test'
import React from 'react'
import { withEstimates,preparePreview } from './helpers/reviewEstimate.mjs'
import { loadFrontend as loadBase, hookHarness, element, renderFrontend } from './helpers/renderFrontend.mjs'

const response = (value, status = 200, headers = {}) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json', ...headers } })
// Model-selection tests isolate readiness; dedicated readiness tests cover that gate.
const ready = () => ({ scope: 'local_configuration_and_guard', generation_verified: false,
  providers: ['openai', 'claude', 'gemini'].map(provider => ({ provider, enabled: true,
    credential_present: true, can_initiate: true, status: 'ready', retry_after_seconds: null })) })
const loadFrontend = (file, fetch, ...args) => loadBase(file, fetch && withEstimates((url, init) =>
  url.endsWith('/api/analysis-readiness') ? response(ready()) : fetch(url, init)), ...args)
const defaults = { openai: 'gpt-6-luna', claude: 'claude-haiku-5-5', gemini: 'gemini-3.6-flash' }
const catalog = (provider = 'openai', status = 'discovered') => ({
  provider, status, discovery_complete: true, discovered_count: 2, pages_fetched: 1, omitted_invalid_ids: 0, hidden_count: 0, policy_version: 'review-catalog-2026-11-23', default_model: defaults[provider], message: 'Metadata only; access and pricing vary.', cache_seconds: 300,
  models: [{ id: defaults[provider], availability: 'listed', compatibility: 'supported', reason: 'Reviewed profile.', recommended: false, selectable: true, is_default: true },
    { id: provider === 'gemini' ? 'gemini-3.8-flash' : provider === 'claude' ? 'claude-opus-5' : 'gpt-6.2-sol', availability: 'listed', compatibility: 'supported', reason: 'Reviewed profile.', recommended: false, selectable: true, is_default: false }],
})
const review = {
  repository: 'example/project', number: 1, summary: 'Synthetic review', findings: [],
  model: 'gpt-6.2-sol-2026-11-23', requested_model: 'gpt-6.2-sol', usage: null,
  coverage: { total_files: 1, analyzed_files: ['app.py'], skipped_files: [], files_not_retrieved: 0, diff_characters: 20, partial: false, warnings: [] },
  disclaimer: 'AI-generated recommendations require verification.',
}
const settle = () => new Promise(resolve => setImmediate(resolve))
const byId = (tree, id) => element(tree, node => node.props?.id === id)
const analyzeButton = tree => element(tree, node => node.type === 'button' && node.props.className?.includes('analysis-button'))

test('catalog API uses a read-only provider-scoped GET', async () => {
  const calls = []
  const api = await loadFrontend('api/models.ts', async (...args) => { calls.push(args); return response(catalog()) })
  const data = await api.fetchModelCatalog('openai', new AbortController().signal)
  assert.equal(data.default_model, 'gpt-6-luna')
  assert.equal(calls[0][0], 'http://127.0.0.1:8000/api/models?provider=openai')
  assert.equal(calls[0][1].method, 'GET')
  assert.equal(calls.length, 1)
})
test('catalog rejects cross-provider, malformed and duplicate selections', async () => {
  for (const mutate of [
    data => { data.provider = 'gemini' },
    data => { data.models.push(data.models[0]) },
    data => { data.models[0].id = 'https://untrusted.example/model' },
    data => { data.default_model = 'not-in-catalog' },
    data => { data.models[0].availability = 'unavailable' },
  ]) {
    const data = catalog(); mutate(data)
    const api = await loadFrontend('api/models.ts', async () => response(data))
    await assert.rejects(api.fetchModelCatalog('openai', new AbortController().signal), /invalid model catalog/)
  }
})
test('catalog server and network errors are safe', async () => {
  for (const fetch of [async () => response({ detail: 'private-provider-details' }, 503), async () => { throw new Error('private-network-detail') }]) {
    const api = await loadFrontend('api/models.ts', fetch)
    await assert.rejects(api.fetchModelCatalog('openai', new AbortController().signal), failure => !failure.message.includes('private-'))
  }
})
test('analysis sends exactly the selected provider/model after explicit call', async () => {
  let body
  const api = await loadFrontend('api/reviews.ts', async (_url, init) => {
    body = JSON.parse(init.body)
    return response(review, 200, { Location: '/api/reviews/11111111-1111-4111-8111-111111111111' })
  })
  const result = await api.analyzePullRequest('https://github.com/example/project/pull/1', new AbortController().signal, 'openai', 'gpt-6.2-sol')
  assert.equal(body.model, 'gpt-6.2-sol'); assert.equal(body.provider, 'openai')
  assert.equal(result.review.model, 'gpt-6.2-sol-2026-11-23')
})
test('provider switch resets dependent model without generating', async () => {
  const calls = [], h = hookHarness()
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => {
    calls.push([url, init.method])
    const provider = new URL(url).searchParams.get('provider')
    return response(catalog(provider))
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  let tree = draw(); assert.equal(analyzeButton(tree).props.disabled, true)
  await settle(); tree = draw()
  assert.equal(byId(tree, 'review-model').props.value, 'gpt-6-luna')
  byId(tree, 'review-provider').props.onChange({ target: { value: 'gemini' } })
  tree = draw(); assert.equal(byId(tree, 'review-model'), null)
  assert.equal(analyzeButton(tree).props.disabled, true)
  await settle(); tree = draw()
  assert.equal(byId(tree, 'review-model').props.value, 'gemini-3.6-flash')
  assert.equal(calls.length, 2); assert.ok(calls.every(([, method]) => method === 'GET'))
  h.unmount()
})
test('actual form click uses selected model and renders returned identity', async () => {
  const calls = [], h = hookHarness()
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => {
    calls.push([url, init])
    return url.includes('/api/models') ? response(catalog()) : response(review)
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  byId(tree, 'review-model').props.onChange({ target: { value: 'gpt-6.2-sol' } })
  tree = await preparePreview(draw); assert.equal(analyzeButton(tree).props.disabled, false)
  analyzeButton(tree).props.onClick(); await settle(); await settle(); tree = draw()
  const posts = calls.filter(([, init]) => init.method === 'POST')
  assert.equal(posts.length, 1); assert.equal(JSON.parse(posts[0][1].body).model, 'gpt-6.2-sol')
  const identity = element(tree, node => typeof node.type === 'function' && node.props.actual === review.model)
  assert.equal(identity.props.requested, 'gpt-6.2-sol'); assert.equal(analyzeButton(tree).props.disabled, true)
  h.unmount()
})
test('empty catalog disables analysis and preserves explicit choice requirement', async () => {
  const h = hookHarness(), data = catalog()
  data.status = 'empty'; data.default_model = null
  data.models = [{ ...data.models[0], availability: 'unavailable', selectable: false }]
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async () => response(data), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); const tree = draw()
  assert.equal(byId(tree, 'review-model'), null); assert.equal(analyzeButton(tree).props.disabled, true)
  h.unmount()
})
test('stale catalog response cannot overwrite a newer provider selection', async () => {
  let release
  const first = new Promise(resolve => { release = resolve }), h = hookHarness()
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async url => new URL(url).searchParams.get('provider') === 'openai' ? first : response(catalog('claude')), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  let tree = draw(); byId(tree, 'review-provider').props.onChange({ target: { value: 'claude' } })
  draw(); await settle(); release(response(catalog('openai'))); await settle(); tree = draw()
  assert.equal(byId(tree, 'review-model').props.value, 'claude-haiku-5-5')
  h.unmount()
})
test('identity display retains historical unknown requests', async () => {
  const { default: Identity } = await loadFrontend('components/ModelIdentity.tsx')
  const old = renderFrontend(Identity, { actual: 'historical-model' })
  assert.match(old, /historical-model/); assert.match(old, /Not recorded/)
  const current = renderFrontend(Identity, { actual: 'actual-version', requested: 'selected-alias' })
  assert.match(current, /actual-version/); assert.match(current, /selected-alias/)
})

test('an explicitly invalid model never becomes a silent default request', async () => {
  const api = await loadFrontend('api/reviews.ts', () => assert.fail('No request for invalid selection'))
  for (const model of ['', ' ', 'https://untrusted.example/model', null]) {
    await assert.rejects(api.analyzePullRequest('https://github.com/example/project/pull/1', new AbortController().signal, 'openai', model), /valid compatible review model/)
  }
})

test('large catalogs retain specialized, unknown and adapter-required IDs without making them selectable', async () => {
  const data = catalog()
  data.models.push(...Array.from({ length: 75 }, (_, i) => ({ id: `org/model-${i}`, availability: 'listed', selectable: false, is_default: false, compatibility: i % 2 ? 'unknown' : 'requires_adapter', reason: 'Compatibility needs review.', recommended: false })))
  data.models.push({ id: 'tts-1', availability: 'listed', selectable: false, is_default: false, compatibility: 'incompatible', reason: 'Speech API.', recommended: false })
  data.discovered_count = data.models.length
  const api = await loadFrontend('api/models.ts', async () => response(data))
  const value = await api.fetchModelCatalog('openai', new AbortController().signal)
  assert.equal(value.models.length, 78); assert.equal(value.models.filter(m => m.selectable).length, 2)
})
test('catalog rejects unsupported models advertised as selectable', async () => {
  for (const compatibility of ['requires_adapter', 'incompatible', 'unknown']) {
    const data = catalog(); data.models[0].compatibility = compatibility
    const api = await loadFrontend('api/models.ts', async () => response(data))
    await assert.rejects(api.fetchModelCatalog('openai', new AbortController().signal), /invalid model catalog/)
  }
})
test('disabled models are absent from dropdown and cannot initiate analysis', async () => {
  const h = hookHarness(), data = catalog(), calls = []
  data.models.push({ id: 'claude-sonnet-5-5', availability: 'listed', compatibility: 'requires_adapter', reason: 'Different thinking configuration.', recommended: false, selectable: false, is_default: false })
  data.discovered_count = 3
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => { calls.push(init.method); return response(data) }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  const option = element(tree, node => node.type === 'option' && node.props.value === 'claude-sonnet-5-5')
  assert.equal(option, null)
  byId(tree, 'review-model').props.onChange({ target: { value: 'claude-sonnet-5-5' } })
  tree = draw(); assert.equal(analyzeButton(tree).props.disabled, true)
  analyzeButton(tree).props.onClick(); await settle(); assert.deepEqual(calls, ['GET'])
  h.unmount()
})
test('partial discovery exposes counts and warnings without fabricating completeness', async () => {
  const data = catalog(); data.status = 'partial'; data.discovery_complete = false; data.pages_fetched = 7
  data.message = 'Discovery is incomplete; absent models are unknown.'
  const api = await loadFrontend('api/models.ts', async () => response(data))
  const value = await api.fetchModelCatalog('openai', new AbortController().signal)
  assert.equal(value.discovery_complete, false); assert.equal(value.pages_fetched, 7)
  const h = hookHarness()
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async () => response(data), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); const tree = draw()
  assert.match(JSON.stringify(tree), /not fully verified/); assert.match(JSON.stringify(tree), /Discovery is incomplete/)
  h.unmount()
})

test('recommended and other model groups remain separate without changing selected default', async () => {
  const h = hookHarness(), data = catalog('gemini')
  data.models[1].recommended = true
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async url => response(new URL(url).searchParams.get('provider') === 'gemini' ? data : catalog()), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  byId(tree, 'review-provider').props.onChange({ target: { value: 'gemini' } })
  draw(); await settle(); tree = draw()
  assert.equal(byId(tree, 'review-model').props.value, 'gemini-3.6-flash')
  const recommended = element(tree, node => node.type === 'optgroup' && node.props.label === 'Recommended for code review')
  assert.equal(recommended.props.children[0].props.value, 'gemini-3.8-flash')
  assert.ok(element(tree, node => node.type === 'optgroup' && node.props.label === 'Other supported models'))
  h.unmount()
})
test('catalog reports hidden counts without displaying hidden model IDs', async () => {
  const h = hookHarness(), data = catalog(); data.discovered_count = 8; data.hidden_count = 6
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async () => response(data), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); const tree = draw()
  assert.match(JSON.stringify(tree), /hidden by policy/); assert.doesNotMatch(JSON.stringify(tree), /gpt-4\.1/)
  assert.match(JSON.stringify(tree), /Obsolete models and incompatible modalities are hidden/)
  h.unmount()
})
test('an unavailable model cannot be mislabeled recommended', async () => {
  const data = catalog(); data.models[0].recommended = true; data.models[0].selectable = false
  data.default_model = null
  const api = await loadFrontend('api/models.ts', async () => response(data))
  await assert.rejects(api.fetchModelCatalog('openai', new AbortController().signal), /invalid model catalog/)
})
test('recommended selection sends only the explicitly chosen model and does not run on load', async () => {
  const h = hookHarness(), data = catalog(), calls = []
  data.models[1].recommended = true
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => { calls.push([url,init]); return response(url.includes('/api/models') ? data : review) }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw(); assert.equal(calls.length,1); assert.equal(calls[0][1].method,'GET')
  byId(tree,'review-model').props.onChange({ target: { value: 'gpt-6.2-sol' } })
  tree = await preparePreview(draw); analyzeButton(tree).props.onClick(); await settle(); await settle()
  assert.equal(calls.length,2); assert.equal(JSON.parse(calls[1][1].body).model,'gpt-6.2-sol')
  h.unmount()
})

test('Claude reasoning-only models remain in diagnostics but are absent from dropdown', async () => {
  const data = catalog('claude'); data.discovered_count = 3
  data.models.push({ id: 'claude-sonnet-5-5', availability: 'listed', selectable: false,
    is_default: false, recommended: false, compatibility: 'requires_adapter',
    reason: 'Requires a between_tools thinking adapter; the existing adapter sends disabled thinking.' })
  const h = hookHarness(), calls = []
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => {
    calls.push(init.method)
    return response(new URL(url).searchParams.get('provider') === 'claude' ? data : catalog())
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  byId(tree,'review-provider').props.onChange({ target: { value: 'claude' } })
  draw(); await settle(); tree = draw()
  const option = element(tree, node => node.type === 'option' && node.props.value === 'claude-sonnet-5-5')
  assert.equal(option,null); assert.match(JSON.stringify(tree),/between_tools thinking adapter/)
  assert.equal(byId(tree,'review-model').props.value,'claude-haiku-5-5')
  assert.deepEqual(calls,['GET','GET']); h.unmount()
})

test('unverified backend-selectable fallbacks are hidden and cannot trigger analysis', async () => {
  const data = catalog(); data.status = 'fallback'; data.discovery_complete = null
  data.models = [{ ...data.models[0], availability: 'unverified' }]
  const h = hookHarness(), calls = []
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (_url, init) => { calls.push(init.method); return response(data) }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  assert.equal(byId(tree,'review-model'),null); assert.match(JSON.stringify(tree),/No selectable, verified models/)
  assert.equal(analyzeButton(tree).props.disabled,true)
  analyzeButton(tree).props.onClick(); await settle(); assert.deepEqual(calls,['GET'])
  h.unmount()
})
test('dropdown contains only eligible options and retains recommended ordering', async () => {
  const data = catalog(); data.models[1].recommended = true
  data.models.push({ ...data.models[0], id:'unverified-model', availability:'unverified' },
    { ...data.models[0], id:'unavailable-model', availability:'unavailable', selectable:false },
    { ...data.models[0], id:'incompatible-model', selectable:false, compatibility:'incompatible' })
  const h = hookHarness()
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async () => response(data), h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); const tree = draw(), selector = byId(tree,'review-model')
  for (const id of ['unverified-model','unavailable-model','incompatible-model']) assert.equal(element(selector,n=>n.type==='option'&&n.props.value===id),null)
  const groups = React.Children.toArray(selector.props.children)
  assert.equal(groups[0].props.label,'Recommended for code review')
  assert.equal(groups[0].props.children[0].props.value,'gpt-6.2-sol')
  assert.equal(groups[1].props.children[0].props.value,'gpt-6-luna')
  h.unmount()
})
test('provider change chooses an eligible model when the configured default is unavailable', async () => {
  const data = catalog('gemini'); data.default_model = null
  data.models[0].selectable = false; data.models[0].availability = 'unavailable'; data.models[1].recommended = true
  const h = hookHarness(), calls = []
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url,init) => {
    calls.push(init.method); return response(new URL(url).searchParams.get('provider')==='gemini'?data:catalog())
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); let tree = draw()
  byId(tree,'review-model').props.onChange({ target:{ value:'gpt-6.2-sol' } });tree=draw()
  byId(tree,'review-provider').props.onChange({ target:{ value:'gemini' } });draw();await settle();tree=draw()
  assert.equal(byId(tree,'review-model').props.value,'gemini-3.8-flash')
  assert.equal(element(byId(tree,'review-model'),n=>n.type==='option'&&n.props.value==='gemini-3.6-flash'),null)
  assert.deepEqual(calls,['GET','GET']);h.unmount()
})
test('history and saved detail retain historical model IDs without loading catalogs', async () => {
  const id='11111111-1111-4111-8111-111111111111'
  const saved={id,pr_url:'https://github.com/example/project/pull/1',repository_owner:'example',repository_name:'project',pr_number:1,
    provider:'OpenAI',model_identifier:'gpt-4.1',requested_model_identifier:null,summary:'Saved historical result',status:'completed',
    input_tokens:null,output_tokens:null,files_analyzed:1,diff_characters_analyzed:20,is_partial:false,
    created_at:'2026-11-13T01:00:00Z',finding_count:0,findings:[],reviewed_files:[],disclaimer:'Developer verification required.'}
  for(const page of ['ReviewHistoryPage','ReviewDetailPage']) {
    const h=hookHarness(),calls=[]
    const module=await loadFrontend(`pages/${page}.tsx`,async (url,init)=>{
      calls.push([url,init.method]);assert.ok(!url.includes('/api/models'));assert.equal(init.method,'GET')
      return response(page==='ReviewHistoryPage'?{items:[saved],total:1,limit:10,offset:0}:saved)
    },h.hooks,{'react-router':{useSearchParams:()=>[new URLSearchParams(),()=>{}],useParams:()=>({reviewId:id})}})
    const draw=()=>{h.reset();return module.default()}
    draw();await settle();await settle();const tree=draw()
    const identity=element(tree,n=>typeof n.type==='function'&&n.props.actual==='gpt-4.1')
    assert.ok(identity,`${page} should show its recorded historical model`)
    assert.equal(identity.props.requested,null);assert.equal(calls.length,1);h.unmount()
  }
})
test('comparison retains historical models and never discovers or analyzes on render', async () => {
  const {readFile}=await import('node:fs/promises')
  const data=JSON.parse(await readFile(new URL('../../docs/comparison-response.example.json',import.meta.url),'utf8'))
  const saved=data.providers.find(item=>item.review!==null).review
  saved.model_identifier='gpt-4.1';saved.requested_model_identifier=null
  const module=await loadFrontend('pages/ComparisonPage.tsx',()=>assert.fail('Comparison rendering must not fetch models or generate'))
  const html=renderFrontend(module.ComparisonContent,{state:{status:'ready',data}})
  assert.match(html,/gpt-4\.1/);assert.match(html,/Not recorded/);assert.doesNotMatch(html,/<select/)
})
