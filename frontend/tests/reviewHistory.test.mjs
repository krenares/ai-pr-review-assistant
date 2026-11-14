import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import vm from 'node:vm'

// Run the actual API modules with a synthetic public URL and mocked fetch.
// No dotenv files, browser, network access, or extra test dependencies are used.
async function api(filename, fetch) {
  const directory = fileURLToPath(new URL('../src/api/', import.meta.url))
  const context = vm.createContext({ fetch, AbortSignal, URL })
  const modules = new Map()
  async function moduleFor(file) {
    if (modules.has(file)) return modules.get(file)
    const module = path.basename(file) === 'config.ts'
      ? new vm.SyntheticModule(['apiBaseUrl'], function () { this.setExport('apiBaseUrl', 'http://127.0.0.1:8000') }, { context, identifier: file })
      : new vm.SourceTextModule(stripTypeScriptTypes(await readFile(file, 'utf8'), {
        mode: 'transform', sourceUrl: file,
      }), { context, identifier: file })
    modules.set(file, module)
    return module
  }
  const module = await moduleFor(path.join(directory, filename))
  await module.link((specifier, parent) => moduleFor(path.resolve(path.dirname(parent.identifier), `${specifier}.ts`)))
  await module.evaluate()
  return module.namespace
}

const id = '00000000-0000-0000-0000-000000000001'
const childId = '00000000-0000-0000-0000-000000000002'
const summary = {
  id, pr_url: 'https://github.com/example/synthetic/pull/1', repository_owner: 'example', repository_name: 'synthetic',
  pr_number: 1, provider: 'OpenAI', model_identifier: 'synthetic-model', summary: 'Synthetic test fixture only.', status: 'completed',
  input_tokens: null, output_tokens: null, files_analyzed: 1, diff_characters_analyzed: 20, is_partial: true,
  created_at: '2026-11-13T01:00:00Z',
}
const detail = { ...summary, findings: [], reviewed_files: [], disclaimer: 'Developer verification required.' }
const response = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } })
const signal = () => new AbortController().signal

test('history pagination uses only GET and preserves real zero counts', async () => {
  const requests = []
  const client = await api('reviewHistory.ts', async (url, options) => {
    requests.push({ url, options })
    return response({ items: [{ ...summary, finding_count: 0 }], total: 11, limit: 10, offset: 10 })
  })
  const page = await client.fetchReviewHistory(10, signal())
  assert.equal(page.items[0].finding_count, 0)
  assert.equal(page.total, 11)
  assert.equal(requests[0].url, 'http://127.0.0.1:8000/api/reviews?limit=10&offset=10')
  assert.equal(requests[0].options.method, 'GET')
  assert.equal(requests[0].options.redirect, 'error')
})

test('empty history stays empty', async () => {
  const client = await api('reviewHistory.ts', async () => response({ items: [], total: 0, limit: 10, offset: 0 }))
  const page = await client.fetchReviewHistory(0, signal())
  assert.equal(page.items.length, 0)
  assert.equal(page.total, 0)
})

test('direct saved-review reads never request analysis or GitHub', async () => {
  const requests = []
  const saved = { ...detail,
    findings: [{ id: childId, file_path: 'app.py', severity: 'High', category: 'Bug', title: 'Synthetic fixture',
      explanation: 'Synthetic explanation', recommendation: 'Synthetic fix', line_number: 12 }],
    reviewed_files: [{ id: childId, file_path: 'app.py', analyzed: true, skip_reason: null }],
  }
  const client = await api('reviewHistory.ts', async (url, options) => {
    requests.push(url)
    assert.equal(options.method, 'GET')
    return response(saved)
  })
  const result = await client.fetchSavedReview(id, signal())
  assert.equal(result.findings[0].recommendation, 'Synthetic fix')
  assert.equal(result.findings[0].line_number, 12)
  assert.equal(result.input_tokens, null)
  assert.equal(result.is_partial, true)
  assert.deepEqual(requests, [`http://127.0.0.1:8000/api/reviews/${id}`])
})

test('zero-findings saved reviews remain valid', async () => {
  const client = await api('reviewHistory.ts', async () => response(detail))
  assert.equal((await client.fetchSavedReview(id, signal())).findings.length, 0)
})

test('invalid addresses and pagination do not fetch anything', async () => {
  const client = await api('reviewHistory.ts', () => assert.fail('No request expected'))
  await assert.rejects(client.fetchSavedReview('not-a-uuid', signal()), /invalid/)
  for (const [offset, limit] of [[-1, 10], [100001, 10], [0, 0], [0, 101]]) {
    await assert.rejects(client.fetchReviewHistory(offset, signal(), limit), /pagination/)
  }
})

test('HTTP failures are safe and distinguish missing reviews', async () => {
  for (const status of [404, 503]) {
    const client = await api('reviewHistory.ts', async () => new Response('private-server-diagnostic', { status }))
    await assert.rejects(client.fetchSavedReview(id, signal()), error => {
      assert.equal(error.status, status)
      assert.equal(error.message.includes('private-server-diagnostic'), false)
      return true
    })
  }
})

test('malformed history and mismatched detail responses are rejected', async () => {
  for (const data of [{ items: [{ ...summary }], total: 1, limit: 10, offset: 0 },
    { items: [], total: -1, limit: 10, offset: 0 }, { items: [], total: 0, limit: 20, offset: 0 }]) {
    const client = await api('reviewHistory.ts', async () => response(data))
    await assert.rejects(client.fetchReviewHistory(0, signal()), /unexpected/)
  }
  const client = await api('reviewHistory.ts', async () => response({ ...detail, id: childId }))
  await assert.rejects(client.fetchSavedReview(id, signal()), /unexpected/)
})

test('network failures are reported without upstream diagnostic text', async () => {
  const client = await api('reviewHistory.ts', async () => { throw new Error('private-network-diagnostic') })
  await assert.rejects(client.fetchReviewHistory(0, signal()), error => {
    assert.match(error.message, /failed or timed out/)
    assert.equal(error.message.includes('private-network-diagnostic'), false)
    return true
  })
})

test('Location links accept only the expected internal saved-review path', async () => {
  const client = await api('reviewHistory.ts', () => assert.fail('No request expected'))
  assert.equal(client.savedReviewPath(`/api/reviews/${id}`), `/reviews/history/${id}`)
  for (const location of [null, '', `https://external.example/api/reviews/${id}`, '//external.example',
    '/api/reviews/not-an-id', `/api/reviews/${id}?redirect=evil`]) assert.equal(client.savedReviewPath(location), null)
})

test('manual analysis retains the response and extracts its saved link', async () => {
  const client = await api('reviews.ts', async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:8000/api/reviews/analyze')
    assert.equal(options.method, 'POST')
    assert.equal(JSON.parse(options.body).provider, 'openai')
    return new Response(JSON.stringify({ summary: 'Mocked analysis only' }), {
      headers: { Location: `/api/reviews/${id}`, 'Content-Type': 'application/json' },
    })
  })
  const result = await client.analyzePullRequest(summary.pr_url, signal())
  assert.equal(result.review.summary, 'Mocked analysis only')
  assert.equal(result.savedPath, `/reviews/history/${id}`)
})

test('manual Claude selection sends one request to only the selected provider', async () => {
  let requests = 0
  const client = await api('reviews.ts', async (url, options) => {
    requests += 1
    assert.equal(url, 'http://127.0.0.1:8000/api/reviews/analyze')
    assert.equal(options.method, 'POST')
    assert.equal(JSON.parse(options.body).provider, 'claude')
    return new Response(JSON.stringify({ summary: 'Synthetic Claude review' }), {
      headers: { Location: `/api/reviews/${id}` },
    })
  })
  assert.equal(requests, 0)
  const result = await client.analyzePullRequest(summary.pr_url, signal(), 'claude')
  assert.equal(requests, 1)
  assert.equal(result.savedPath, `/reviews/history/${id}`)
})

test('saved Anthropic reviews are accepted by history and detail readers', async () => {
  const saved = { ...detail, provider: 'Anthropic', model_identifier: 'claude-haiku-5-5' }
  const client = await api('reviewHistory.ts', async url => response(url.includes('?')
    ? { items: [{ ...saved, finding_count: 0 }], total: 1, limit: 10, offset: 0 }
    : saved))
  assert.equal((await client.fetchReviewHistory(0, signal())).items[0].provider, 'Anthropic')
  assert.equal((await client.fetchSavedReview(id, signal())).model_identifier, 'claude-haiku-5-5')
})

test('Gemini is explicitly selected and never calls another provider', async () => {
  let calls = 0
  const client = await api('reviews.ts', async (url, options) => {
    calls += 1
    assert.equal(url, 'http://127.0.0.1:8000/api/reviews/analyze')
    assert.equal(options.method, 'POST')
    assert.equal(JSON.parse(options.body).provider, 'gemini')
    return new Response(JSON.stringify({ summary: 'Mocked Gemini review' }), { headers: { Location: `/api/reviews/${id}` } })
  })
  assert.equal(calls, 0)
  assert.equal((await client.analyzePullRequest(summary.pr_url, signal(), 'gemini')).savedPath, `/reviews/history/${id}`)
  assert.equal(calls, 1)
})

test('saved Gemini reviews are accepted without inventing history data', async () => {
  const saved = { ...detail, provider: 'Gemini', model_identifier: 'gemini-3.6-flash-001' }
  const client = await api('reviewHistory.ts', async url => response(url.includes('?')
    ? { items: [{ ...saved, finding_count: 0 }], total: 1, limit: 10, offset: 0 } : saved))
  assert.equal((await client.fetchReviewHistory(0, signal())).items[0].provider, 'Gemini')
  assert.equal((await client.fetchSavedReview(id, signal())).model_identifier, 'gemini-3.6-flash-001')
})
