import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'

const example = JSON.parse(await readFile(new URL('../../docs/comparison-response.example.json', import.meta.url), 'utf8'))
const ID = '00000000-0000-0000-0000-000000000009', HEAD = 'a'.repeat(40), BASE = 'b'.repeat(40)
const signal = () => new AbortController().signal
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })
function fixture() {
  const ai = structuredClone(example), review = ai.providers[0].review
  ai.providers = ['OpenAI', 'Anthropic', 'Gemini'].map((provider, i) => ({ provider, status: 'available', review: {
    ...structuredClone(review), stored_provider: provider, model_identifier: `synthetic-${provider}`,
    review_id: `00000000-0000-0000-0000-00000000000${i + 1}`,
  } }))
  ai.available_providers = ['OpenAI', 'Anthropic', 'Gemini']; ai.missing_providers = []
  const scan = { id: ID, pr_url: 'https://github.com/example/synthetic/pull/1', repository_owner: 'example', repository_name: 'synthetic',
    pr_number: 1, head_repository: 'fork/synthetic', head_sha: HEAD, base_sha: BASE, baseline_sha: BASE, baseline_status: 'available',
    engine: 'Semgrep CE', engine_version: '1.185.0', rules_version: 'synthetic-v1', rules_sha256: 'c'.repeat(64),
    status: 'completed', duration_ms: 42, started_at: null, completed_at: null, created_at: '2026-11-16T12:00:00Z',
    changed_files: 1, files_not_retrieved: 0, warnings: [], disclaimer: 'Verify rule findings.',
    files: [{ id: ID, file_path: 'app.py', previous_path: null, change_status: 'modified', language: 'Python',
      revision_side: 'head', analysis_revision: HEAD, status: 'analyzed', reason: null, content_sha256: null }],
    findings: ['head', 'baseline'].map((side, i) => ({ id: `00000000-0000-0000-0000-00000000001${i}`, revision_side: side,
      analysis_revision: side === 'head' ? HEAD : BASE, rule_id: 'synthetic.rule', file_path: 'app.py', start_line: 1, end_line: 1,
      start_column: 1, end_column: 3, original_severity: 'WARNING', normalized_severity: 'High',
      message: `Synthetic ${side} rule finding.`, coverage_status: 'complete_file', attribution: 'not_assessed' })) }
  return { repository: 'example/synthetic', pr_number: 1, status: 'available', ai,
    static_analysis: { selection: 'latest_completed', status: 'available', scan }, revision_alignment: 'unknown', historical_ai_revision: null,
    limitations: ['Historical AI revisions were not stored.', 'Only completed records are selected.'], disclaimer: 'Verify saved recommendations.' }
}
function noAI(data) {
  data.ai.providers = data.ai.providers.map(slot => ({ provider: slot.provider, status: 'missing', review: null }))
  data.ai.available_providers = []; data.ai.missing_providers = ['OpenAI', 'Anthropic', 'Gemini']
}
function noStatic(data) { data.static_analysis.status = 'missing'; data.static_analysis.scan = null }

test('quality client makes one explicit GET for normalized repository/PR and no scan or AI POST', async () => {
  let calls = 0
  const api = await loadFrontend('api/qualityAssessment.ts', async (url, options) => {
    calls++; assert.equal(url, 'http://127.0.0.1:8000/api/quality-assessment?repository=example%2Fsynthetic&pr_number=1')
    assert.equal(options.method, 'GET'); assert.equal(options.redirect, 'error'); return response(fixture())
  })
  assert.equal(calls, 0)
  const data = await api.fetchQualityAssessment(' Example/Synthetic ', ' 1 ', signal())
  assert.equal(calls, 1); assert.equal(data.static_analysis.scan.id, ID)
})

test('invalid repository and PR number never fetch saved assessment', async () => {
  const api = await loadFrontend('api/qualityAssessment.ts')
  for (const [repository, number] of [['', '1'], ['a/b/c', '1'], ['a/b', ''], ['a/b', '0'], ['a/b', '-1'], ['a/b', '1.5'], ['a/b', '2147483648']]) {
    await assert.rejects(api.fetchQualityAssessment(repository, number, signal()), /Enter/)
  }
})

test('missing sources and completely empty assessment remain successful explicit states', async () => {
  for (const kind of ['ai', 'static', 'all']) {
    const data = fixture()
    if (kind !== 'static') noAI(data)
    if (kind !== 'ai') noStatic(data)
    if (kind === 'all') data.status = 'empty'
    const api = await loadFrontend('api/qualityAssessment.ts', async () => response(data))
    const result = await api.fetchQualityAssessment('example/synthetic', '1', signal())
    assert.equal(result.status, kind === 'all' ? 'empty' : 'available')
  }
})

test('malformed provenance, inconsistent missing slots and false revision alignment are rejected', async () => {
  for (const mutate of [d => { d.ai.providers.reverse() }, d => { d.static_analysis.scan.pr_number = 2 },
    d => { d.static_analysis.scan.repository_name = 'other' }, d => { d.static_analysis.scan.status = 'partial' },
    d => { d.revision_alignment = 'same' }, d => { d.historical_ai_revision = HEAD },
    d => { d.ai.repository = 'other/repo' }, d => { d.status = 'empty' }]) {
    const data = fixture(); mutate(data)
    const api = await loadFrontend('api/qualityAssessment.ts', async () => response(data))
    await assert.rejects(api.fetchQualityAssessment('example/synthetic', '1', signal()), /unexpected/)
  }
})

test('API failures and network errors are sanitized and never retried', async () => {
  for (const status of [404, 503]) {
    let calls = 0
    const api = await loadFrontend('api/qualityAssessment.ts', async () => { calls++; return new Response('private diagnostic', { status }) })
    await assert.rejects(api.fetchQualityAssessment('example/synthetic', '1', signal()), error => !error.message.includes('private diagnostic'))
    assert.equal(calls, 1)
  }
  const api = await loadFrontend('api/qualityAssessment.ts', async () => { throw new Error('private diagnostic') })
  await assert.rejects(api.fetchQualityAssessment('example/synthetic', '1', signal()), /failed or timed out/)
})

test('combined report preserves AI order, static head/baseline separation and saved-detail links', async () => {
  const data = fixture(), { default: Results } = await loadFrontend('components/QualityAssessmentResults.tsx')
  const html = renderFrontend(Results, { data })
  assert.ok(html.indexOf('id="provider-OpenAI"') < html.indexOf('id="provider-Anthropic"'))
  assert.ok(html.indexOf('id="provider-Anthropic"') < html.indexOf('id="provider-Gemini"'))
  for (const slot of data.ai.providers) assert.ok(html.includes(`href="/reviews/history/${slot.review.review_id}"`))
  assert.ok(html.includes(`href="/static-analysis/history/${ID}"`))
  for (const text of ['synthetic-OpenAI', 'synthetic-v1', 'Synthetic head rule finding.', 'Synthetic baseline rule finding.',
    'Head findings (1)', 'Baseline findings (1)', 'Original scanner severity:', 'WARNING', 'Normalized: High', HEAD, BASE]) assert.ok(html.includes(text), text)
})

test('zero-finding reviews and zero-finding static scans are distinct from missing analysis', async () => {
  const data = fixture(); data.static_analysis.scan.findings = []
  data.ai.providers[1] = { provider: 'Anthropic', status: 'missing', review: null }
  data.ai.available_providers = ['OpenAI', 'Gemini']; data.ai.missing_providers = ['Anthropic']
  const { default: Results } = await loadFrontend('components/QualityAssessmentResults.tsx')
  const html = renderFrontend(Results, { data })
  assert.match(html, /Findings \(0\)/); assert.match(html, /Head findings \(0\)/)
  assert.equal((html.match(/No saved review<\/span>/g) || []).length, 1)
  assert.equal(html.includes('No completed saved static scan</span>'), false)
  noStatic(data)
  assert.match(renderFrontend(Results, { data }), /No completed saved static scan/)
})

test('unknown revisions and partial AI coverage are prominent without inventing agreement or totals', async () => {
  const data = fixture()
  const { default: Results } = await loadFrontend('components/QualityAssessmentResults.tsx')
  const html = renderFrontend(Results, { data })
  for (const text of ['Revision alignment is unknown', 'Historical AI review revisions were not stored', 'Partial PR analysis',
    'do not establish agreement or accuracy', 'No combined unique-defect count', 'Not stored']) assert.ok(html.includes(text), text)
  assert.match(html, /<details><summary>Selection and coverage limitations/)
})

test('empty combined report accurately describes absent completed results', async () => {
  const data = fixture(); noAI(data); noStatic(data); data.status = 'empty'
  const { default: Results } = await loadFrontend('components/QualityAssessmentResults.tsx')
  assert.match(renderFrontend(Results, { data }), /No completed saved analyses/)
})

test('prefilled combined page stays idle until explicit action, and state messages are accessible', async () => {
  const { default: Page, QualityContent } = await loadFrontend('pages/QualityAssessmentPage.tsx')
  const html = renderFrontend(Page, {}, '/quality-assessment?repository=example%2Fsynthetic&pr_number=1')
  assert.match(html, /value="example\/synthetic"/); assert.match(html, /value="1"/)
  assert.match(html, /Choose a pull request/)
  assert.match(renderFrontend(QualityContent, { state: { status: 'loading' } }), /role="status"/)
  assert.match(renderFrontend(QualityContent, { state: { status: 'error', message: 'Safe error' } }), /role="alert">Safe error/)
})

test('quality form validates locally, prevents duplicate GETs and displays saved results', async () => {
  const harness = hookHarness(); let calls = 0, finish
  const { default: Page } = await loadFrontend('pages/QualityAssessmentPage.tsx', async (_, options) => {
    calls++; assert.equal(options.method, 'GET'); return new Promise(resolve => { finish = () => resolve(response(fixture())) })
  }, harness.hooks, { 'react-router': { useSearchParams: () => [new URLSearchParams()] } })
  const page = () => { harness.reset(); return Page() }
  const submit = () => element(page(), e => e.type === 'form').props.onSubmit({ preventDefault() {} })
  await submit(); assert.equal(calls, 0); assert.ok(element(page(), e => e.props?.role === 'alert'))
  element(page(), e => e.props?.id === 'quality-repository').props.onChange({ target: { value: 'example/synthetic' } })
  element(page(), e => e.props?.id === 'quality-number').props.onChange({ target: { value: '1' } })
  const pending = submit(); await submit(); assert.equal(calls, 1)
  assert.equal(element(page(), e => e.type === 'button').props.disabled, true)
  finish(); await pending
  assert.equal(element(page(), e => e.props?.state).props.state.status, 'ready')
  harness.unmount()
})

test('comparison links to combined report and direct route renders without automatic reads', async () => {
  const { default: Comparison } = await loadFrontend('pages/ComparisonPage.tsx')
  assert.match(renderFrontend(Comparison, {}), /href="\/quality-assessment"/)
  const { default: App } = await loadFrontend('App.tsx')
  const html = renderFrontend(App, {}, '/quality-assessment')
  assert.match(html, /Combined Software Quality Assessment/); assert.match(html, /Choose a pull request/)
})
