import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'
import test from 'node:test'
import { transformWithOxc } from 'vite'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { signedInAuth } from './helpers/renderFrontend.mjs'

const directory = fileURLToPath(new URL('../src/', import.meta.url))
const fixture = JSON.parse(await readFile(new URL('../../docs/comparison-response.example.json', import.meta.url), 'utf8'))
const signal = () => new AbortController().signal
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })

// Compile and execute the actual TS/TSX modules with mocked fetch; no network or new dependencies.
async function load(filename, fetch = () => assert.fail('Unexpected network request'), hooks = null) {
  const context = vm.createContext({ fetch, AbortSignal, AbortController, URLSearchParams, URL, console })
  const cache = new Map()
  async function moduleFor(file) {
    if (cache.has(file)) return cache.get(file)
    let module
    if (!file.startsWith('/')) {
      const exports = { ...await import(file), ...(file === 'react' && hooks ? hooks : {}) }
      module = new vm.SyntheticModule(Object.keys(exports), function () {
        for (const key of Object.keys(exports)) this.setExport(key, exports[key])
      }, { context, identifier: file })
    } else if (file.endsWith('/auth/AuthContext.tsx')) {
      // Pre-authentication comparison tests describe the signed-in administrator view.
      const exports = signedInAuth()
      module = new vm.SyntheticModule(Object.keys(exports), function () {
        for (const key of Object.keys(exports)) this.setExport(key, exports[key])
      }, { context, identifier: file })
    } else if (file.endsWith('/api/config.ts')) {
      module = new vm.SyntheticModule(['apiBaseUrl'], function () { this.setExport('apiBaseUrl', 'http://127.0.0.1:8000') }, { context, identifier: file })
    } else {
      const { code: source } = await transformWithOxc(await readFile(file, 'utf8'), file, {
        jsx: { runtime: 'automatic' },
      })
      module = new vm.SourceTextModule(source, { context, identifier: file })
    }
    cache.set(file, module)
    return module
  }
  const module = await moduleFor(path.join(directory, filename))
  await module.link(async (specifier, parent) => {
    if (!specifier.startsWith('.')) return moduleFor(specifier)
    const base = path.resolve(path.dirname(parent.identifier), specifier)
    let resolved = `${base}.ts`
    try { await readFile(resolved) } catch { resolved = `${base}.tsx` }
    return moduleFor(resolved)
  })
  await module.evaluate()
  return module.namespace
}
const render = (Component, props) => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(Component, props)))
function allProviders() {
  const data = structuredClone(fixture)
  const review = data.providers[0].review
  data.providers = ['OpenAI', 'Anthropic', 'Gemini'].map((provider, i) => ({ provider, status: 'available', review: {
    ...structuredClone(review), stored_provider: provider, model_identifier: `synthetic-${provider}`,
    review_id: `00000000-0000-0000-0000-00000000000${i + 1}`,
  } }))
  data.available_providers = ['OpenAI', 'Anthropic', 'Gemini']
  data.missing_providers = []
  return data
}

test('comparison sends one explicit GET with normalized repository; never analyzes', async () => {
  let calls = 0
  const client = await load('api/comparison.ts', async (url, options) => {
    calls++
    assert.equal(url, 'http://127.0.0.1:8000/api/reviews/comparison?repository=example%2Fsynthetic&pr_number=1')
    assert.equal(options.method, 'GET'); assert.equal(options.redirect, 'error')
    return response(allProviders())
  })
  assert.equal(calls, 0)
  const result = await client.fetchComparison(' Example/Synthetic ', '1', signal())
  assert.equal(result.providers.length, 3); assert.equal(calls, 1)
})

test('invalid repository and PR inputs are rejected before fetching', async () => {
  const client = await load('api/comparison.ts')
  for (const [repository, number] of [['', '1'], ['owner/..', '1'], ['https://github.com/o/r', '1'], ['a/b/c', '1'], ['a/b', '0'], ['a/b', '-1'], ['a/b', '1.5'], ['a/b', '1e2'], ['a/b', '2147483648']]) {
    await assert.rejects(client.fetchComparison(repository, number, signal()), /Enter/)
  }
})

test('PR number normalization accepts 1 and range boundaries, rejects invalid values without fetching', async () => {
  const client = await load('api/comparison.ts')
  for (const [input, expected] of [['1', 1], [' 1 ', 1], ['1\t', 1], ['2', 2], ['2147483647', 2147483647]]) {
    assert.equal(client.comparisonQuery('krenares/ai-pr-review-test-cases', input).pr_number, expected)
  }
  for (const input of ['', ' ', '0', '-1', '1.0', '1.5', 'abc', '1e2', '+1', '1 2', '2147483648', '999999999999999999999']) {
    await assert.rejects(client.fetchComparison('krenares/ai-pr-review-test-cases', input, signal()), /positive whole PR number/)
  }
})

test('missing-provider response preserves zero findings and null metrics', async () => {
  const client = await load('api/comparison.ts', async () => response(fixture))
  const data = await client.fetchComparison('example/synthetic', '1', signal())
  assert.equal(data.providers[0].review.finding_count, 0)
  assert.equal(data.providers[1].review, null)
  assert.equal(data.providers[0].review.usage.thinking_tokens, null)
  assert.equal(data.providers[0].review.estimated_cost_usd, null)
})

test('HTTP and network failures are sanitized; 404 is an empty result', async () => {
  for (const status of [404, 422, 503]) {
    const client = await load('api/comparison.ts', async () => new Response('private diagnostic', { status }))
    await assert.rejects(client.fetchComparison('example/synthetic', '1', signal()), error => error.status === status && !error.message.includes('private diagnostic'))
  }
  const client = await load('api/comparison.ts', async () => { throw new Error('private diagnostic') })
  await assert.rejects(client.fetchComparison('example/synthetic', '1', signal()), /failed or timed out/)
})

test('malformed response, inconsistent severity counts, identity, and provider order fail safely', async () => {
  for (const mutate of [d => { d.repository = 'other/repo' }, d => { d.providers.reverse() },
    d => { d.providers[0].review.finding_counts_by_severity.High = 1 },
    d => { d.providers[0].review.usage.total_tokens = 999 }, d => { d.providers[0].review.review_id = 'invalid' }]) {
    const data = structuredClone(fixture); mutate(data)
    const client = await load('api/comparison.ts', async () => response(data))
    await assert.rejects(client.fetchComparison('example/synthetic', '1', signal()), /unexpected/)
  }
})

test('three available providers render in stable order with links and model identifiers', async () => {
  const { default: Results } = await load('components/ComparisonResults.tsx')
  const html = render(Results, { data: allProviders() })
  assert.ok(html.indexOf('id="provider-OpenAI"') < html.indexOf('id="provider-Anthropic"'))
  assert.ok(html.indexOf('id="provider-Anthropic"') < html.indexOf('id="provider-Gemini"'))
  assert.match(html, /Claude \(Anthropic\)/); assert.match(html, /Google Gemini/)
  for (const slot of allProviders().providers) {
    assert.ok(html.includes(slot.review.model_identifier))
    assert.ok(html.includes(`href="/reviews/history/${slot.review.review_id}"`))
  }
  assert.match(html, /do not establish agreement or accuracy/)
})

test('missing reviews differ clearly from saved zero-findings reviews', async () => {
  const { default: Results } = await load('components/ComparisonResults.tsx')
  const html = render(Results, { data: fixture })
  assert.equal((html.match(/No saved review<\/span>/g) || []).length, 2)
  assert.match(html, /Findings \(0\)/)
  assert.match(html, /does not establish that the PR is defect-free/)
})

test('severity distribution and expandable findings preserve explanation and fix', async () => {
  const data = allProviders(), review = data.providers[0].review
  review.finding_count = 1; review.finding_counts_by_severity.High = 1
  review.findings = [{ id: '00000000-0000-0000-0000-000000000099', file_path: 'calculator.py', severity: 'High', category: 'Bug', title: 'Synthetic finding', explanation: 'Synthetic evidence', recommendation: 'Synthetic correction', line_number: 3 }]
  const client = await load('api/comparison.ts', async () => response(data))
  const validated = await client.fetchComparison('example/synthetic', '1', signal())
  const { default: Results } = await load('components/ComparisonResults.tsx')
  const html = render(Results, { data: validated })
  for (const text of ['Findings (1)', 'Synthetic finding', 'Synthetic evidence', 'Synthetic correction', 'Source line 3', 'calculator.py', 'Bug']) assert.ok(html.includes(text))
  assert.match(html, /<details><summary>/); assert.match(html, /severity--high[^]*?High[^]*?<strong>1<\/strong>/)
})

test('partial and unknown coverage, skipped files, and absent costs are honest', async () => {
  const data = allProviders()
  data.providers[0].review.coverage.reviewed_files.push({ id: '00000000-0000-0000-0000-000000000099', file_path: 'large.py', analyzed: false, skip_reason: 'Diff limit' })
  data.providers[1].review.coverage = { ...data.providers[1].review.coverage, file_details_status: 'not_recorded', reviewed_files: [], analyzed_files: null, skipped_files: null }
  const { default: Results } = await load('components/ComparisonResults.tsx')
  const html = render(Results, { data })
  for (const text of ['Partial PR analysis', 'Skipped: Diff limit', 'File coverage details not recorded.', 'Estimated cost', 'Not stored', 'Total PR files and coverage percentage are not stored']) assert.ok(html.includes(text))
  assert.equal(html.includes('$0'), false)
})

test('idle, loading, empty and error states render accessible feedback', async () => {
  const { ComparisonContent } = await load('pages/ComparisonPage.tsx')
  assert.match(render(ComparisonContent, { state: { status: 'idle' } }), /Choose a pull request/)
  assert.match(render(ComparisonContent, { state: { status: 'loading' } }), /role="status".*Loading saved model reviews/)
  assert.match(render(ComparisonContent, { state: { status: 'empty', message: 'No matching reviews.' } }), /No saved reviews/)
  assert.match(render(ComparisonContent, { state: { status: 'error', message: 'Storage unavailable.' } }), /role="alert">Storage unavailable/)
})

test('initial page renders labeled fields and explicit action without any fetch', async () => {
  const { default: Page } = await load('pages/ComparisonPage.tsx')
  const html = render(Page, {})
  assert.match(html, /for="comparison-repository"/); assert.match(html, /for="comparison-number"/)
  assert.match(html, /Compare saved reviews/); assert.match(html, /Saved results only\. No new analysis/)
})

// Exercise actual form handlers and state transitions without a browser or DOM dependency.
function hookHarness() {
  const values = []; let cursor = 0
  return {
    reset: () => { cursor = 0 },
    hooks: {
      useState(initial) { const i = cursor++; if (!(i in values)) values[i] = initial; return [values[i], value => { values[i] = value }] },
      useRef(initial) { const i = cursor++; if (!(i in values)) values[i] = { current: initial }; return values[i] },
      useEffect() {},
    },
  }
}
function element(root, predicate) {
  if (!root || typeof root !== 'object') return null
  if (predicate(root)) return root
  for (const child of React.Children.toArray(root.props?.children)) {
    const found = element(child, predicate); if (found) return found
  }
  return null
}

test('form validates locally, then loads only on submit and finishes with saved results', async () => {
  const harness = hookHarness(); let finish; let calls = 0
  const { default: Page } = await load('pages/ComparisonPage.tsx', async () => {
    calls++; return new Promise(resolve => { finish = () => resolve(response(fixture)) })
  }, harness.hooks)
  const page = () => { harness.reset(); return Page() }
  const submit = tree => element(tree, e => e.type === 'form').props.onSubmit({ preventDefault() {} })
  await submit(page())
  assert.equal(calls, 0)
  assert.ok(element(page(), e => e.props?.role === 'alert'))
  element(page(), e => e.props?.id === 'comparison-repository').props.onChange({ target: { value: 'Example/Synthetic' } })
  element(page(), e => e.props?.id === 'comparison-number').props.onChange({ target: { value: '1' } })
  assert.equal(calls, 0)
  const pending = submit(page())
  assert.equal(calls, 1)
  assert.equal(element(page(), e => e.type === 'button').props.disabled, true)
  assert.equal(element(page(), e => e.props?.state).props.state.status, 'loading')
  finish(); await pending
  assert.equal(element(page(), e => e.props?.state).props.state.status, 'ready')
  assert.equal(element(page(), e => e.type === 'button').props.disabled, false)
})

test('form maps no saved reviews to empty state and server failures to error state', async () => {
  for (const [status, expected] of [[404, 'empty'], [503, 'error']]) {
    const harness = hookHarness()
    const { default: Page } = await load('pages/ComparisonPage.tsx', async () => new Response('private diagnostic', { status }), harness.hooks)
    const page = () => { harness.reset(); return Page() }
    element(page(), e => e.props?.id === 'comparison-repository').props.onChange({ target: { value: 'example/synthetic' } })
    element(page(), e => e.props?.id === 'comparison-number').props.onChange({ target: { value: '1' } })
    await element(page(), e => e.type === 'form').props.onSubmit({ preventDefault() {} })
    const state = element(page(), e => e.props?.state).props.state
    assert.equal(state.status, expected)
    assert.equal(state.message.includes('private diagnostic'), false)
  }
})

test('reported repository and PR 1 submit successfully, including pasted surrounding whitespace', async () => {
  for (const input of ['1', ' 1 ']) {
    const data = structuredClone(fixture)
    data.repository = 'krenares/ai-pr-review-test-cases'
    const template = data.providers[0].review
    data.providers = [
      { provider: 'OpenAI', status: 'missing', review: null },
      ...['Anthropic', 'Gemini'].map((provider, i) => ({ provider, status: 'available', review: {
        ...structuredClone(template), stored_provider: provider, model_identifier: `synthetic-${provider}`,
        review_id: `00000000-0000-0000-0000-00000000000${i + 2}`,
      } })),
    ]
    data.available_providers = ['Anthropic', 'Gemini']; data.missing_providers = ['OpenAI']
    let calls = 0
    const harness = hookHarness()
    const { default: Page } = await load('pages/ComparisonPage.tsx', async (url, options) => {
      calls++
      assert.equal(url, 'http://127.0.0.1:8000/api/reviews/comparison?repository=krenares%2Fai-pr-review-test-cases&pr_number=1')
      assert.equal(options.method, 'GET')
      return response(data)
    }, harness.hooks)
    const page = () => { harness.reset(); return Page() }
    element(page(), e => e.props?.id === 'comparison-repository').props.onChange({ target: { value: data.repository } })
    element(page(), e => e.props?.id === 'comparison-number').props.onChange({ target: { value: input } })
    await element(page(), e => e.type === 'form').props.onSubmit({ preventDefault() {} })
    assert.equal(calls, 1)
    assert.equal(element(page(), e => e.props?.role === 'alert'), null)
    const state = element(page(), e => e.props?.state).props.state
    assert.equal(state.status, 'ready')
    const { default: Results } = await load('components/ComparisonResults.tsx')
    const html = render(Results, { data: state.data })
    assert.equal((html.match(/No saved review<\/span>/g) || []).length, 1)
    assert.match(html, /synthetic-Anthropic/); assert.match(html, /synthetic-Gemini/)
  }
})
