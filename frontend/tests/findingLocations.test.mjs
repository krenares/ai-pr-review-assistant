import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { loadFrontend as loadBase, renderFrontend, hookHarness, element } from './helpers/renderFrontend.mjs'
import {withEstimates,preparePreview} from './helpers/reviewEstimate.mjs'
const loadFrontend=(file,fetch,...args)=>loadBase(file,fetch&&withEstimates(fetch),...args)
const settle = () => new Promise(resolve => setImmediate(resolve))
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })
const id = '00000000-0000-0000-0000-000000000001'

test('patch, source and unavailable locations stay distinct without inferred lines', async () => {
  const { default: View, SavedPartialNotice } = await loadFrontend('components/FindingLocation.tsx')
  assert.match(renderFrontend(View, { line: 3, kind: 'patch' }), /patch position, not source line/)
  assert.match(renderFrontend(View, { line: 7, kind: 'source' }), /Source line 7/)
  for (const kind of ['patch', 'source']) {
    const html = renderFrontend(View, { line: null, kind })
    assert.match(html, /location unavailable/); assert.match(html, /no line inferred/)
    assert.doesNotMatch(html, /line (0|1|null)/)
  }
  const notice = renderFrontend(SavedPartialNotice)
  assert.match(notice, /finding locations were incomplete or uncertain/)
  assert.match(notice, /Original warnings are not stored/)
  assert.doesNotMatch(notice, /Some files or diff content were not analyzed/)
})

test('saved Partial findings preserve content and show unavailable locations through GET only', async () => {
  const h = hookHarness(), calls = []
  const data = { id, pr_url: 'https://github.com/example/project/pull/1', repository_owner: 'example', repository_name: 'project', pr_number: 1,
    provider: 'Anthropic', model_identifier: 'historical-model', summary: 'Synthetic saved review', status: 'completed',
    input_tokens: 10, output_tokens: 20, files_analyzed: 1, diff_characters_analyzed: 30, is_partial: true, created_at: '2026-11-28T12:00:00Z',
    findings: [{ id, file_path: 'app.js', severity: 'Medium', category: 'Bug', title: 'Validate the input', explanation: 'A null input fails.', recommendation: 'Restore the check.', line_number: null }],
    reviewed_files: [], disclaimer: 'Developer verification required.' }
  const module = await loadFrontend('pages/ReviewDetailPage.tsx', async (url, init) => { calls.push([url, init.method]); return response(data) }, h.hooks,
    { 'react-router': { useParams: () => ({ reviewId: id }), useSearchParams: () => [new URLSearchParams(), () => {}] } })
  const draw = () => { h.reset(); return module.default() }
  draw(); await settle(); await settle()
  const tree = draw(), html = renderFrontend(() => tree)
  for (const text of ['Source location unavailable', 'Partial PR analysis', 'A null input fails.', 'Restore the check.', 'historical-model']) assert.ok(html.includes(text))
  assert.equal(calls.length, 1); assert.equal(calls[0][1], 'GET'); assert.ok(calls[0][0].endsWith(`/api/reviews/${id}`))
  h.unmount()
})

test('comparison and combined reports expose null locations without claiming omitted files', async () => {
  const data = JSON.parse(await readFile(new URL('../../docs/comparison-response.example.json', import.meta.url), 'utf8'))
  const saved = data.providers.find(p => p.status === 'available').review
  saved.findings = [{ id, file_path: 'app.js', severity: 'Medium', category: 'Bug', title: 'Synthetic finding', explanation: 'Synthetic explanation.', recommendation: 'Synthetic correction.', line_number: null }]
  saved.finding_count = 1
  saved.finding_counts_by_severity = { Critical: 0, High: 0, Medium: 1, Low: 0 }
  saved.coverage.is_partial = true
  const { default: View } = await loadFrontend('components/ComparisonResults.tsx')
  for (const compact of [false, true]) {
    const html = renderFrontend(View, { data, compact })
    assert.match(html, /Source location unavailable/)
    assert.match(html, /Input coverage or finding locations/)
    assert.doesNotMatch(html, /Some files or diff content were not analyzed/)
  }
})


test('live results retain Partial warning and finding content with no invented patch position', async () => {
  const h = hookHarness(), calls = []
  const ready = { scope: 'local_configuration_and_guard', generation_verified: false, providers: ['openai', 'claude', 'gemini'].map(provider => ({ provider, enabled: true, credential_present: true, can_initiate: true, status: 'ready', retry_after_seconds: null })) }
  const catalog = { provider: 'openai', status: 'discovered', discovery_complete: true, discovered_count: 1, pages_fetched: 1, omitted_invalid_ids: 0, hidden_count: 0, policy_version: 'synthetic', default_model: 'gpt-6-luna', message: 'Synthetic metadata', cache_seconds: 300,
    models: [{ id: 'gpt-6-luna', availability: 'listed', compatibility: 'supported', reason: 'Synthetic profile', recommended: true, selectable: true, is_default: true }] }
  const review = { repository: 'example/project', number: 1, summary: 'Synthetic review', model: 'gpt-6-luna', usage: null, disclaimer: 'Verify findings.',
    findings: [{ file_path: 'app.js', severity: 'Medium', category: 'Bug', title: 'Validate input', explanation: 'Null input fails.', recommended_fix: 'Restore validation.', diff_line: null }],
    coverage: { total_files: 1, analyzed_files: ['app.js'], skipped_files: [], files_not_retrieved: 0, diff_characters: 30, partial: true, warnings: ['An unreliable diff line reference was removed.'] } }
  const module = await loadFrontend('components/ReviewAnalysis.tsx', async (url, init) => {
    calls.push([url, init.method]); return response(url.endsWith('/api/analysis-readiness') ? ready : url.includes('/api/models') ? catalog : review)
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({ url: 'https://github.com/example/project/pull/1' }) }
  draw(); await settle(); await settle(); let tree = await preparePreview(draw)
  const button = element(tree, n => n.type === 'button' && n.props.className?.includes('analysis-button'))
  assert.equal(button.props.disabled, false); button.props.onClick()
  await settle(); await settle(); tree = draw()
  const html = renderFrontend(() => tree)
  for (const text of ['Patch location unavailable', 'Partial PR analysis', 'An unreliable diff line reference was removed.', 'Null input fails.', 'Restore validation.']) assert.ok(html.includes(text), text)
  assert.equal(calls.filter(([, method]) => method === 'POST').length, 1)
  h.unmount()
})
