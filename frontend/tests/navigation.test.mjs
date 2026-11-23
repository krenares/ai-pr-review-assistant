import assert from 'node:assert/strict'
import test from 'node:test'
import { loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'

test('Combined Assessment follows Static Analysis and precedes Settings exactly once', async () => {
  const { navigation } = await loadFrontend('navigation.ts')
  const index = navigation.findIndex(item => item.title === 'Combined Assessment')
  assert.ok(index > 0)
  assert.equal(navigation[index - 1].title, 'Static Analysis')
  assert.equal(navigation[index + 1].title, 'Settings')
  assert.equal(navigation[index].to, '/quality-assessment')
  assert.equal(navigation.filter(item => item.to === '/quality-assessment').length, 1)
})

test('existing assessment route highlights its accessible sidebar link, including query and trailing slash', async () => {
  const { default: App } = await loadFrontend('App.tsx')
  for (const route of ['/quality-assessment', '/quality-assessment/', '/quality-assessment?repository=example/project&pr_number=1']) {
    const html = renderFrontend(App, {}, route)
    const link = html.match(/<a\b[^>]*href="\/quality-assessment"[^>]*>/g)
      ?.find(tag => tag.includes('aria-label="Combined Assessment"'))
    assert.ok(link)
    assert.match(link, /aria-current="page"/)
    assert.match(link, /class="nav-item active"/)
    assert.doesNotMatch(link, /tabindex="-1"/i)
    assert.match(html, /Combined Software Quality Assessment/)
    assert.match(html, /Read-only\. This action never retrieves GitHub code/)
    assert.match(html, /aria-label="Main navigation"/)
  }
})

test('comparison keeps its assessment link while the sidebar activates only the current page', async () => {
  const { default: App } = await loadFrontend('App.tsx')
  const html = renderFrontend(App, {}, '/comparison')
  assert.match(html, /class="nav-item active"[^>]*href="\/comparison"/)
  const assessment = html.match(/<a\b[^>]*aria-label="Combined Assessment"[^>]*>/)?.[0]
  assert.ok(assessment)
  assert.doesNotMatch(assessment, /aria-current|nav-item active/)
  assert.match(html, /href="\/quality-assessment"[^>]*>Combined Quality Assessment<\/a>/)
})
