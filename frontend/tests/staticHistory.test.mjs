import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'

const ID = '00000000-0000-0000-0000-000000000001'
const CHILD = '00000000-0000-0000-0000-000000000002'
const HEAD = 'a'.repeat(40), BASE = 'b'.repeat(40)
const signal = () => new AbortController().signal
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })
const tick = () => new Promise(resolve => setImmediate(resolve))
function summary() {
  return { id: ID, pr_url: 'https://github.com/example/synthetic/pull/1', repository_owner: 'example', repository_name: 'synthetic',
    pr_number: 1, head_repository: 'fork/synthetic', head_sha: HEAD, base_sha: BASE, baseline_sha: BASE, baseline_status: 'available',
    engine: 'Semgrep CE', engine_version: '1.185.0', rules_version: 'synthetic-v1', rules_sha256: 'c'.repeat(64), status: 'completed',
    duration_ms: 42, started_at: null, completed_at: null, created_at: '2026-11-14T12:00:00Z', changed_files: 1, files_not_retrieved: 0 }
}
function detail() {
  return { ...summary(), warnings: [], disclaimer: 'Developer verification required.',
    findings: [{ id: CHILD, revision_side: 'head', analysis_revision: HEAD, rule_id: 'synthetic.rule', file_path: 'app.py',
      start_line: 1, end_line: 1, start_column: 1, end_column: 3, original_severity: 'WARNING', normalized_severity: 'High',
      message: 'Synthetic saved finding.', coverage_status: 'complete_file', attribution: 'not_assessed' }],
    files: [{ id: CHILD, file_path: 'app.py', previous_path: null, change_status: 'modified', language: 'Python', revision_side: 'head',
      analysis_revision: HEAD, status: 'analyzed', reason: null, content_sha256: null }] }
}
const pageData = (items = [], total = items.length, offset = 0) => ({ items, total, limit: 10, offset })

test('static history pagination uses only GET and keeps zero counts', async () => {
  const requests = []
  const api = await loadFrontend('api/staticHistory.ts', async (url, options) => {
    requests.push(url); assert.equal(options.method, 'GET'); assert.equal(options.redirect, 'error')
    return response(pageData([{ ...summary(), finding_count: 0, baseline_finding_count: 0 }], 11, 10))
  })
  const data = await api.fetchStaticHistory(10, signal())
  assert.equal(data.items[0].finding_count, 0); assert.equal(data.items[0].baseline_finding_count, 0)
  assert.deepEqual(requests, ['http://127.0.0.1:8000/api/static-analyses?limit=10&offset=10'])
})

test('saved scan reads and refreshes use only the scan detail GET, never POST or GitHub', async () => {
  let requests = 0
  const api = await loadFrontend('api/staticHistory.ts', async (url, options) => {
    requests++; assert.equal(url, `http://127.0.0.1:8000/api/static-analyses/${ID}`); assert.equal(options.method, 'GET')
    return response(detail())
  })
  const data = await api.fetchSavedStaticScan(ID, signal())
  await api.fetchSavedStaticScan(ID, signal())
  assert.equal(requests, 2); assert.equal(data.findings[0].normalized_severity, 'High')
})

test('invalid scan IDs and pagination are rejected without networking', async () => {
  const api = await loadFrontend('api/staticHistory.ts')
  for (const id of ['invalid', '../scan', '', ID + '?x=1']) await assert.rejects(api.fetchSavedStaticScan(id, signal()), /address is invalid/)
  for (const [offset, limit] of [[-1, 10], [100001, 10], [0, 0], [0, 101]]) await assert.rejects(api.fetchStaticHistory(offset, signal(), limit), /pagination/)
})

test('malformed history metadata and mismatched saved records fail safely', async () => {
  const invalidPages = [pageData([{ ...summary(), finding_count: -1, baseline_finding_count: 0 }]),
    { ...pageData(), limit: 99 }, { ...pageData(), total: -1 }]
  for (const data of invalidPages) {
    const api = await loadFrontend('api/staticHistory.ts', async () => response(data))
    await assert.rejects(api.fetchStaticHistory(0, signal()), /unexpected/)
  }
  for (const mutate of [d => { d.id = CHILD }, d => { d.findings[0].analysis_revision = BASE },
    d => { d.findings[0].normalized_severity = 'WARNING' }, d => { d.files[0].id = 'invalid' },
    d => { d.created_at = 'invalid' }]) {
    const data = detail(); mutate(data)
    const api = await loadFrontend('api/staticHistory.ts', async () => response(data))
    await assert.rejects(api.fetchSavedStaticScan(ID, signal()), /unexpected/)
  }
})

test('404, storage errors and failed networking have safe scan-specific messages', async () => {
  for (const status of [404, 503]) {
    const api = await loadFrontend('api/staticHistory.ts', async () => new Response('private diagnostic', { status }))
    await assert.rejects(api.fetchSavedStaticScan(ID, signal()), error => {
      assert.equal(error.status, status); assert.equal(error.message.includes('private'), false)
      assert.match(error.message, /static scan/); return true
    })
  }
  const api = await loadFrontend('api/staticHistory.ts', async () => { throw new Error('private diagnostic') })
  await assert.rejects(api.fetchStaticHistory(0, signal()), /failed or timed out/)
})

test('saved detail mapping preserves both revisions, nullable/critical severities and unknown metadata', async () => {
  const data = detail()
  data.findings[0].normalized_severity = null; data.findings[0].original_severity = null
  data.findings.push({ ...data.findings[0], id: '00000000-0000-0000-0000-000000000003', revision_side: 'baseline', analysis_revision: BASE, normalized_severity: 'Critical' })
  const api = await loadFrontend('api/staticHistory.ts', async () => response(data))
  const saved = await api.fetchSavedStaticScan(ID, signal()), display = api.staticScanDisplay(saved)
  assert.equal(display.findings[0].severity, null); assert.equal(display.baseline_findings[0].severity, 'Critical')
  assert.equal(display.completed_at, null); assert.equal(display.scan_id, ID)
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  const html = renderFrontend(Results, { result: display, showSavedLink: false })
  for (const text of ['Normalized: Not provided', 'Normalized: Critical', 'Head findings (1)', 'Baseline findings (1)']) assert.ok(html.includes(text))
  assert.equal(html.includes('Open saved scan'), false)
})

test('scan results link to the existing persisted scan ID without triggering a request', async () => {
  const api = await loadFrontend('api/staticHistory.ts')
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  assert.ok(renderFrontend(Results, { result: api.staticScanDisplay(detail()) }).includes(`href="/static-analysis/history/${ID}"`))
})

async function resourcePage(filename, fetch, params = {}) {
  const harness = hookHarness(); let search = new URLSearchParams(params.search || '')
  const router = { useParams: () => ({ scanId: params.scanId || ID }), useSearchParams: () => [search, next => { search = new URLSearchParams(next) }] }
  const { default: Page } = await loadFrontend(filename, fetch, harness.hooks, { 'react-router': router })
  const page = () => { harness.reset(); return Page() }
  const html = () => renderFrontend(() => page(), {})
  return { page, html, harness, search: () => search.toString() }
}

test('history renders loading, empty, server-error and invalid-pagination states', async () => {
  for (const [fetch, expected, search] of [
    [async () => response(pageData()), 'No saved static scans yet', ''],
    [async () => new Response('private', { status: 503 }), 'Could not load scan history', ''],
    [() => assert.fail('Invalid pagination must not fetch'), 'Invalid static history pagination', 'offset=invalid'],
  ]) {
    const view = await resourcePage('pages/StaticHistoryPage.tsx', fetch, { search })
    assert.match(view.html(), /Loading saved static scans/)
    await tick()
    assert.ok(view.html().includes(expected)); view.harness.unmount()
  }
})

test('history displays metadata, paginates and refreshes through GETs only', async () => {
  const requests = []
  const view = await resourcePage('pages/StaticHistoryPage.tsx', async (url, options) => {
    requests.push(url); assert.equal(options.method, 'GET')
    const offset = Number(new URL(url).searchParams.get('offset'))
    return response(pageData([{ ...summary(), finding_count: 0, baseline_finding_count: 0 }], 11, offset))
  })
  view.page(); await tick()
  const html = view.html()
  for (const text of ['example/synthetic', '#1', 'Semgrep CE', '1.185.0', 'completed', '0 head', '0 baseline', '2026']) assert.ok(html.includes(text), text)
  assert.ok(html.includes(`/static-analysis/history/${ID}?offset=0`))
  element(view.page(), e => e.type === 'button' && e.props.children === 'Next').props.onClick()
  assert.equal(view.search(), 'offset=10')
  view.page(); await tick()
  assert.match(view.html(), /Showing 11/)
  element(view.page(), e => e.type === 'button' && e.props.children === 'Refresh').props.onClick()
  view.page(); await tick()
  assert.equal(requests.length, 3)
  assert.ok(requests.every(url => url.includes('/api/static-analyses?')))
  view.harness.unmount()
})

test('saved detail renders shared results, saved date and a pagination-preserving back link', async () => {
  const requests = []
  const view = await resourcePage('pages/StaticScanDetailPage.tsx', async (url, options) => {
    requests.push(url); assert.equal(options.method, 'GET'); return response(detail())
  }, { search: 'offset=10' })
  assert.match(view.html(), /Loading saved static scan/); await tick()
  const html = view.html()
  for (const text of ['Saved Static Scan', 'Synthetic saved finding.', 'Original scanner severity:', 'WARNING', 'Normalized: High', '2026']) assert.ok(html.includes(text))
  assert.ok(html.includes('href="/static-analysis/history?offset=10"'))
  assert.equal(html.includes('Open saved scan'), false)
  element(view.page(), e => e.type === 'button' && e.props.children === 'Refresh').props.onClick()
  view.page(); await tick(); assert.equal(requests.length, 2)
  assert.ok(requests.every(url => url.endsWith(`/api/static-analyses/${ID}`)))
  view.harness.unmount()
})

test('saved zero-findings, unavailable baseline and partial coverage remain honest', async () => {
  const data = detail()
  Object.assign(data, { findings: [], status: 'partial', baseline_sha: null, baseline_status: 'unavailable', duration_ms: null, warnings: ['Synthetic coverage warning.'] })
  data.files.push({ ...data.files[0], id: '00000000-0000-0000-0000-000000000003', file_path: 'large.py', status: 'skipped', reason: 'Source size limit.' })
  const view = await resourcePage('pages/StaticScanDetailPage.tsx', async () => response(data))
  view.page(); await tick()
  const html = view.html()
  for (const text of ['Head findings (0)', 'Baseline unavailable', 'Partial static analysis', 'Synthetic coverage warning.', 'Source size limit.', 'Not provided']) assert.ok(html.includes(text), text)
  view.harness.unmount()
})

test('invalid ID, missing scan and server failure are distinct detail states without starting scans', async () => {
  for (const [scanId, fetch, expected] of [
    ['invalid', () => assert.fail('Invalid ID must not fetch'), 'Invalid scan address'],
    [ID, async () => new Response('private', { status: 404 }), 'Scan not found'],
    [ID, async () => new Response('private', { status: 503 }), 'Could not load saved scan'],
  ]) {
    const view = await resourcePage('pages/StaticScanDetailPage.tsx', fetch, { scanId })
    view.page(); await tick(); assert.ok(view.html().includes(expected)); view.harness.unmount()
  }
})

test('direct history/detail routes retain active Static Analysis navigation and never POST on render', async () => {
  const { default: App } = await loadFrontend('App.tsx')
  for (const route of ['/static-analysis/history', `/static-analysis/history/${ID}`]) {
    const html = renderFrontend(App, {}, route)
    assert.match(html, /class="nav-item active"[^>]*href="\/static-analysis"/)
    assert.match(html, /Loading saved static scan/)
    assert.equal(html.includes('Run Static Analysis</button>'), false)
  }
})

test('switching saved scan addresses aborts the old GET and ignores its late response', async () => {
  const pending = [], params = { scanId: ID }
  const view = await resourcePage('pages/StaticScanDetailPage.tsx', async (url, options) => {
    assert.equal(options.method, 'GET')
    return new Promise(resolve => pending.push({ url, signal: options.signal, resolve }))
  }, params)
  view.page(); assert.equal(pending.length, 1)
  params.scanId = CHILD
  view.page(); assert.equal(pending.length, 2); assert.equal(pending[0].signal.aborted, true)
  const newer = detail(); newer.id = CHILD; newer.repository_name = 'newer'
  pending[1].resolve(response(newer)); await tick()
  assert.ok(view.html().includes('example/newer'))
  const older = detail(); older.repository_name = 'older'
  pending[0].resolve(response(older)); await tick()
  assert.ok(view.html().includes('example/newer')); assert.equal(view.html().includes('example/older'), false)
  view.harness.unmount()
})
