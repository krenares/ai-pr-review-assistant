import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'

const HEAD = 'a'.repeat(40), BASE = 'b'.repeat(40)
const signal = () => new AbortController().signal
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })
function fixture() {
  const finding = revision => ({ file_path: 'app.py', rule_id: 'synthetic.rule', severity: 'High', original_severity: 'WARNING',
    message: 'Synthetic rule finding for tests only.', start_line: 2, end_line: 2, start_column: 3, end_column: 8,
    analysis_revision: revision, coverage_status: 'complete_file', attribution: 'not_assessed' })
  return {
    scan_id: '00000000-0000-0000-0000-000000000001', duration_ms: 6405,
    started_at: '2026-11-14T12:00:00Z', completed_at: '2026-11-14T12:00:06.405Z',
    repository: 'example/synthetic', pr_number: 1, head_repository: 'fork/synthetic',
    head_sha: HEAD, base_sha: BASE, baseline_sha: BASE, baseline_status: 'available',
    engine: 'Semgrep CE', engine_version: '1.185.0', rules_version: 'synthetic-v1', rules_sha256: 'c'.repeat(64),
    status: 'completed', changed_files: 1, files_not_retrieved: 0,
    files: ['head', 'baseline'].map(side => ({ file_path: 'app.py', previous_path: null, change_status: 'modified', language: 'Python',
      revision_side: side, analysis_revision: side === 'head' ? HEAD : BASE, status: 'analyzed', reason: null, content_sha256: 'd'.repeat(64) })),
    findings: [finding(HEAD)], baseline_findings: [finding(BASE)], warnings: [], disclaimer: 'Developer verification required.',
  }
}

test('static client sends exactly one POST only when explicitly invoked, using the actual URL contract', async () => {
  let calls = 0
  const api = await loadFrontend('api/staticAnalysis.ts', async (url, options) => {
    calls++
    assert.equal(url, 'http://127.0.0.1:8000/api/static-analyses')
    assert.equal(options.method, 'POST'); assert.equal(options.redirect, 'error')
    assert.deepEqual(JSON.parse(options.body), { url: 'https://github.com/example/synthetic/pull/1' })
    return response(fixture())
  })
  assert.equal(calls, 0)
  const data = await api.runStaticAnalysis(' Example/Synthetic ', ' 1 ', signal())
  assert.equal(calls, 1); assert.equal(data.scan_id, fixture().scan_id)
})

test('invalid fields never initiate a static scan; positive integer boundaries remain valid', async () => {
  const api = await loadFrontend('api/staticAnalysis.ts')
  for (const repository of ['', 'owner/..', 'a/b/c', 'https://github.com/a/b']) {
    await assert.rejects(api.runStaticAnalysis(repository, '1', signal()), /owner\/repo/)
  }
  for (const number of ['', ' ', '0', '-1', '1.5', '1.0', 'abc', '1e2', '2147483648']) {
    await assert.rejects(api.runStaticAnalysis('example/synthetic', number, signal()), /positive whole/)
  }
  assert.equal(api.staticAnalysisInput('a/b', '1').pr_number, 1)
  assert.equal(api.staticAnalysisInput('a/b', '2147483647').pr_number, 2147483647)
})

test('HTTP errors remain sanitized and never retry or fall back', async () => {
  for (const status of [404, 409, 422, 429, 502, 503, 504, 500]) {
    let calls = 0
    const api = await loadFrontend('api/staticAnalysis.ts', async () => { calls++; return new Response('private server diagnostic', { status }) })
    await assert.rejects(api.runStaticAnalysis('example/synthetic', '1', signal()), error => {
      assert.equal(error.message.includes('private server diagnostic'), false)
      return true
    })
    assert.equal(calls, 1)
  }
})

test('network failure warns that the server may still finish, without exposing diagnostics', async () => {
  const api = await loadFrontend('api/staticAnalysis.ts', async () => { throw new Error('private network diagnostic') })
  await assert.rejects(api.runStaticAnalysis('example/synthetic', '1', signal()), error => {
    assert.match(error.message, /backend may still finish/)
    assert.equal(error.message.includes('private network diagnostic'), false)
    return true
  })
})

test('unexpected saved IDs, repository identities, revisions, and metrics fail safely', async () => {
  for (const mutate of [d => { d.scan_id = null }, d => { d.repository = 'other/repository' },
    d => { d.findings[0].analysis_revision = BASE }, d => { d.duration_ms = -1 },
    d => { d.findings[0].original_severity = 'High' }, d => { d.files[0].analysis_revision = BASE },
    d => { d.baseline_sha = null }, d => { d.findings[0].start_line = 0 }, d => { d.rules_sha256 = 'invalid' }]) {
    const data = fixture(); mutate(data)
    const api = await loadFrontend('api/staticAnalysis.ts', async () => response(data))
    await assert.rejects(api.runStaticAnalysis('example/synthetic', '1', signal()), /unexpected static-analysis response/)
  }
})

test('zero findings, unavailable baseline and unknown metadata are accepted without invented values', async () => {
  const data = fixture()
  Object.assign(data, { status: 'partial', baseline_sha: null, baseline_status: 'unavailable', duration_ms: null,
    started_at: null, completed_at: null, findings: [], baseline_findings: [], warnings: ['Baseline unavailable.'] })
  data.files[1] = { ...data.files[1], analysis_revision: null, status: 'skipped', reason: 'Baseline unavailable.', content_sha256: null }
  const api = await loadFrontend('api/staticAnalysis.ts', async () => response(data))
  const result = await api.runStaticAnalysis('example/synthetic', '1', signal())
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  const html = renderFrontend(Results, { result })
  for (const text of ['Partial static analysis', 'Baseline unavailable', 'No rule findings returned', 'Not provided', 'Total finding reports']) assert.ok(html.includes(text))
  assert.equal(html.includes('0 seconds'), false)
})

test('results separate original and normalized severities and head versus baseline reports', async () => {
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  const html = renderFrontend(Results, { result: fixture() })
  for (const text of ['Normalized: High', 'Original scanner severity:', 'WARNING', 'Head findings (1)', 'Baseline findings (1)',
    'synthetic.rule', 'app.py', 'Line 2, column 3', 'Synthetic rule finding', '2 (1 head + 1 baseline)',
    'not a unique-defect count', 'Change attribution not assessed', '6.405 seconds', fixture().scan_id, HEAD, BASE]) assert.ok(html.includes(text), text)
  assert.match(html, /<details><summary>/)
})

test('file coverage reports skip/error/absence reasons and retrieval warnings independently', async () => {
  const data = fixture()
  data.status = 'partial'; data.warnings = ['Synthetic retrieval limit warning.']; data.files_not_retrieved = 1
  data.files.push(...['skipped', 'error', 'not_present'].map((status, i) => ({ ...data.files[0],
    file_path: `file${i}.ts`, status, reason: `Synthetic ${status} reason.`, language: 'TypeScript' })))
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  const html = renderFrontend(Results, { result: data })
  for (const text of ['1 analyzed', '1 skipped', '1 errors', '1 not present', 'Synthetic skipped reason.',
    'Synthetic error reason.', 'Synthetic not_present reason.', 'Synthetic retrieval limit warning.']) assert.ok(html.includes(text), text)
})

test('unavailable coverage does not display zero findings as a clean scan', async () => {
  const data = fixture(); data.status = 'unavailable'; data.files = []; data.findings = []; data.baseline_findings = []
  const { default: Results } = await loadFrontend('components/StaticAnalysisResults.tsx')
  const html = renderFrontend(Results, { result: data })
  assert.match(html, /Complete head analysis unavailable/); assert.match(html, /No file coverage records/)
  assert.match(html, /does not establish that the code is defect-free/)
})

test('static page renders labeled fields and an idle state without fetching', async () => {
  const { default: Page } = await loadFrontend('pages/StaticAnalysisPage.tsx')
  const html = renderFrontend(Page, {})
  assert.match(html, /for="static-repository"/); assert.match(html, /for="static-number"/)
  assert.match(html, /Run Static Analysis/); assert.match(html, /Ready when you are/)
  assert.match(html, /placeholder="e.g. 1"/)
})

test('loading and error messages are accessible and do not fabricate progress', async () => {
  const { StaticAnalysisContent } = await loadFrontend('pages/StaticAnalysisPage.tsx')
  const loading = renderFrontend(StaticAnalysisContent, { state: { status: 'loading' } })
  assert.match(loading, /role="status"/); assert.match(loading, /Live progress percentages are not available/)
  assert.match(loading, /No AI provider/)
  const error = renderFrontend(StaticAnalysisContent, { state: { status: 'error', message: 'Safe error message.' } })
  assert.match(error, /role="alert"/); assert.match(error, /Safe error message/)
})

test('form validates, prevents duplicate submissions and displays persisted results', async () => {
  const harness = hookHarness(); let calls = 0, finish
  const { default: Page } = await loadFrontend('pages/StaticAnalysisPage.tsx', async () => {
    calls++; return new Promise(resolve => { finish = () => resolve(response(fixture())) })
  }, harness.hooks)
  const page = () => { harness.reset(); return Page() }
  const submit = () => element(page(), e => e.type === 'form').props.onSubmit({ preventDefault() {} })
  await submit(); assert.equal(calls, 0); assert.ok(element(page(), e => e.props?.role === 'alert'))
  element(page(), e => e.props?.id === 'static-repository').props.onChange({ target: { value: 'example/synthetic' } })
  element(page(), e => e.props?.id === 'static-number').props.onChange({ target: { value: '1' } })
  assert.equal(calls, 0)
  const pending = submit()
  assert.equal(element(page(), e => e.type === 'button').props.disabled, true)
  assert.equal(element(page(), e => e.props?.state).props.state.status, 'loading')
  await submit(); assert.equal(calls, 1)
  finish(); await pending
  const state = element(page(), e => e.props?.state).props.state
  assert.equal(state.status, 'ready'); assert.equal(state.result.scan_id, fixture().scan_id)
  assert.equal(element(page(), e => e.type === 'button').props.disabled, false)
})

test('unmounting aborts the pending browser request and never resubmits it', async () => {
  const harness = hookHarness(); let capturedSignal, finish, calls = 0
  const { default: Page } = await loadFrontend('pages/StaticAnalysisPage.tsx', async (_, options) => {
    calls++; capturedSignal = options.signal
    return new Promise(resolve => { finish = () => resolve(response(fixture())) })
  }, harness.hooks)
  const page = () => { harness.reset(); return Page() }
  element(page(), e => e.props?.id === 'static-repository').props.onChange({ target: { value: 'example/synthetic' } })
  element(page(), e => e.props?.id === 'static-number').props.onChange({ target: { value: '1' } })
  const pending = element(page(), e => e.type === 'form').props.onSubmit({ preventDefault() {} })
  harness.unmount(); assert.equal(capturedSignal.aborted, true)
  finish(); await pending
  assert.equal(calls, 1); assert.equal(element(page(), e => e.props?.state).props.state.status, 'loading')
})

test('direct static route and active sidebar navigation render without initiating scans', async () => {
  const { default: App } = await loadFrontend('App.tsx')
  const html = renderFrontend(App, {}, '/static-analysis')
  assert.match(html, /aria-current="page"[^>]*class="nav-item active"[^>]*href="\/static-analysis"|class="nav-item active"[^>]*href="\/static-analysis"/)
  assert.match(html, /Ready when you are/)
  assert.match(html, /Run Static Analysis/)
})
