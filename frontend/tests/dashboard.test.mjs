import assert from 'node:assert/strict'
import test from 'node:test'
import { loadFrontend, hookHarness, renderFrontend, element } from './helpers/renderFrontend.mjs'

const response = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const review = {
  id: '11111111-1111-4111-8111-111111111111', pr_url: 'https://github.com/example/project/pull/1',
  repository_owner: 'example', repository_name: 'project', pr_number: 1, provider: 'OpenAI',
  model_identifier: 'historical-model', requested_model_identifier: null, summary: 'Saved synthetic review summary.',
  status: 'completed', input_tokens: null, output_tokens: null, files_analyzed: 1, diff_characters_analyzed: 20,
  is_partial: true, created_at: '2026-11-23T12:00:00Z', finding_count: 2,
}
const fixture = () => ({ scope: 'saved_ai_reviews', total_saved_reviews: 12, total_saved_ai_findings: 31,
  reviews_by_provider: [{ provider: 'OpenAI', saved_reviews: 7 }, { provider: 'Anthropic', saved_reviews: 4 }, { provider: 'Gemini', saved_reviews: 1 }],
  recent_reviews: [structuredClone(review)], recent_limit: 5 })
const signal = () => new AbortController().signal
const settle = () => new Promise(resolve => setImmediate(resolve))

test('dashboard reads a single GET and preserves global totals beyond recent activity', async () => {
  const calls = []
  const api = await loadFrontend('api/dashboard.ts', async (...args) => { calls.push(args); return response(fixture()) })
  const data = await api.fetchDashboard(signal())
  assert.equal(calls.length, 1); assert.equal(calls[0][0], 'http://127.0.0.1:8000/api/dashboard')
  assert.equal(calls[0][1].method, 'GET'); assert.equal(calls[0][1].redirect, 'error')
  assert.equal(data.total_saved_reviews, 12); assert.equal(data.total_saved_ai_findings, 31)
  assert.equal(data.recent_reviews.length, 1); assert.equal(data.recent_reviews[0].finding_count, 2)
})

test('dashboard rejects malformed totals, provider order, scope and recent identifiers', async () => {
  for (const change of [
    data => { data.total_saved_reviews = -1 }, data => { data.total_saved_ai_findings = 1.5 },
    data => { data.reviews_by_provider.reverse() }, data => { data.reviews_by_provider[0].saved_reviews = 100 },
    data => { data.scope = 'benchmark_results' }, data => { data.recent_reviews[0].id = 'invalid-address' },
    data => { data.recent_reviews.push(data.recent_reviews[0]) }, data => { data.recent_limit = 100 },
  ]) {
    const data = fixture(); change(data)
    const api = await loadFrontend('api/dashboard.ts', async () => response(data))
    await assert.rejects(api.fetchDashboard(signal()), /unexpected dashboard response/)
  }
})

test('dashboard errors are sanitized and never substituted with zero counts', async () => {
  for (const fetch of [async () => response({ detail: 'private-database-diagnostic' }, 503), async () => { throw new Error('private-network-detail') }]) {
    const api = await loadFrontend('api/dashboard.ts', fetch)
    await assert.rejects(api.fetchDashboard(signal()), error => !error.message.includes('private-'))
  }
})

test('ready dashboard shows real totals, provider counts, scope, historical models and detail links', async () => {
  const { DashboardOverview } = await loadFrontend('pages/DashboardPage.tsx')
  const html = renderFrontend(DashboardOverview, { state: { status: 'ready', data: fixture() }, onRetry() {} })
  assert.match(html, /Total saved reviews/); assert.match(html, /metric-value">12</); assert.match(html, /metric-value">31</)
  for (const name of ['OpenAI', 'Claude (Anthropic)', 'Google Gemini']) assert.ok(html.includes(name))
  assert.match(html, /historical-model/); assert.match(html, /Not recorded/); assert.match(html, /Partial coverage/)
  assert.match(html, /\/reviews\/history\/11111111-1111-4111-8111-111111111111/)
  assert.match(html, /dateTime="2026-11-23T12:00:00Z"/i)
  assert.match(html, /AI review activity only\. Static-analysis findings are tracked separately/)
  assert.match(html, /not unique defects/)
})

test('empty dashboard shows truthful zero counts and a useful first-review action', async () => {
  const data = fixture(); data.total_saved_reviews = 0; data.total_saved_ai_findings = 0
  data.reviews_by_provider.forEach(provider => { provider.saved_reviews = 0 }); data.recent_reviews = []
  const api = await loadFrontend('api/dashboard.ts', async () => response(data))
  assert.equal((await api.fetchDashboard(signal())).total_saved_reviews, 0)
  const { DashboardOverview } = await loadFrontend('pages/DashboardPage.tsx')
  const html = renderFrontend(DashboardOverview, { state: { status: 'ready', data }, onRetry() {} })
  assert.match(html, /No saved reviews yet/); assert.match(html, /metric-value">0</); assert.match(html, /href="\/reviews\/new"/)
})

test('loading and error states never present unavailable counts as zero', async () => {
  const { DashboardOverview } = await loadFrontend('pages/DashboardPage.tsx')
  const loading = renderFrontend(DashboardOverview, { state: { status: 'loading' }, onRetry() {} })
  assert.match(loading, /role="status"/); assert.match(loading, /Loading saved review activity/); assert.doesNotMatch(loading, /metric-value/)
  let retries = 0
  const state = { status: 'error', error: { message: 'Saved data is unavailable.' } }
  const error = renderFrontend(DashboardOverview, { state, onRetry() {} })
  assert.match(error, /role="alert"/); assert.doesNotMatch(error, /metric-value/)
  const tree = DashboardOverview({ state, onRetry() { retries++ } })
  element(tree, node => node.type === 'button').props.onClick(); assert.equal(retries, 1)
})

test('dashboard mount and manual refresh only retrieve saved data', async () => {
  const calls = [], h = hookHarness()
  const module = await loadFrontend('pages/DashboardPage.tsx', async (url, options) => {
    calls.push([url, options.method]); return response(fixture())
  }, h.hooks)
  const draw = () => { h.reset(); return module.default() }
  draw(); await settle(); let tree = draw()
  element(tree, node => node.type === 'button' && node.props.children === 'Refresh saved data').props.onClick()
  draw(); await settle(); tree = draw()
  assert.equal(calls.length, 2)
  assert.ok(calls.every(([url, method]) => method === 'GET' && url.endsWith('/api/dashboard')))
  const overview = element(tree, node => node.props?.state?.status === 'ready')
  assert.equal(overview.props.state.data.total_saved_reviews, 12)
  h.unmount()
})

test('a failed refresh clears metrics instead of reporting zero or stale data', async () => {
  let requests = 0
  const h = hookHarness()
  const module = await loadFrontend('pages/DashboardPage.tsx', async () => ++requests === 1 ? response(fixture()) : response({ detail: 'private-detail' }, 503), h.hooks)
  const draw = () => { h.reset(); return module.default() }
  draw(); await settle(); let tree = draw()
  element(tree, node => node.type === 'button' && node.props.children === 'Refresh saved data').props.onClick()
  draw(); await settle(); tree = draw()
  assert.ok(element(tree, node => node.props?.state?.status === 'error'))
  assert.equal(element(tree, node => node.props?.state?.status === 'ready'), null)
  h.unmount()
})

test('dashboard quick links and accurate capability descriptions preserve existing routes', async () => {
  const { default: Page } = await loadFrontend('pages/DashboardPage.tsx')
  const html = renderFrontend(Page)
  for (const route of ['/reviews/new', '/comparison', '/static-analysis', '/quality-assessment']) assert.ok(html.includes(`href="${route}"`))
  assert.doesNotMatch(html, /planned for future|not analyzed or saved yet|Not available yet/)
})

test('New Review and Settings describe implemented features without exposing credentials or implying enabled AI', async () => {
  const { default: NewReview } = await loadFrontend('pages/NewReviewPage.tsx')
  const reviewHtml = renderFrontend(NewReview)
  assert.match(reviewHtml, /Completed reviews are saved/); assert.doesNotMatch(reviewHtml, /before future analysis features/)
  const { default: Settings } = await loadFrontend('pages/SettingsPage.tsx')
  const settingsHtml = renderFrontend(Settings)
  for (const name of ['OpenAI', 'Anthropic Claude', 'Google Gemini', 'Semgrep', 'PostgreSQL']) assert.ok(settingsHtml.includes(name))
  assert.match(settingsHtml, /does not confirm live access/); assert.match(settingsHtml, /never enables them automatically/)
  assert.doesNotMatch(settingsHtml, /API_KEY|DATABASE_URL/)
})
