import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend } from './helpers/renderFrontend.mjs'

const REAL_AUTH = { 'src:auth/AuthContext.tsx': null }
const user = { id: '00000000-0000-4000-8000-0000000000c3', email: 'member@example.com', display_name: 'Member Person',
  role: 'user', status: 'active', created_at: '2026-11-01T00:00:00Z' }
const hrefs = html => [...html.matchAll(/href="([^"]+)"/g)].map(match => match[1])

async function app() {
  // Any network request during rendering fails the test.
  return (await loadFrontend('App.tsx', () => assert.fail('The homepage must not request data while rendering'), null, REAL_AUTH)).default
}

test('guests can open the public homepage, log in and sign up without authentication', async () => {
  const App = await app()
  const home = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/')
  assert.equal((home.match(/<h1[\s>]/g) || []).length, 1)
  assert.match(home, /Review pull requests with AI and static analysis/)
  assert.ok(hrefs(home).includes('/login')); assert.ok(hrefs(home).includes('/signup'))
  assert.match(home, /approved by an administrator/)
  assert.doesNotMatch(home, /Go to Dashboard|aria-label="Main navigation"|Account menu/)
  assert.match(home, /aria-label="Appearance: /)
  assert.match(home, /Skip to main content/)
  for (const route of ['/login', '/signup']) {
    const html = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, route)
    assert.match(html, /auth-title/, route); assert.ok(hrefs(html).includes('/'), `${route} links home`)
  }
})

test('signed-in visitors see Go to Dashboard instead of log in and sign up', async () => {
  const App = await app()
  const home = renderFrontend(App, { initialAuth: { status: 'authenticated', user } }, '/')
  assert.match(home, /Go to Dashboard/)
  assert.ok(hrefs(home).includes('/dashboard'))
  assert.ok(!hrefs(home).includes('/login') && !hrefs(home).includes('/signup'))
  assert.doesNotMatch(home, /approved by an administrator before first sign-in|Request access today/)
})

test('no call to action flashes while the session is still being checked', async () => {
  const App = await app()
  const home = renderFrontend(App, { initialAuth: { status: 'loading' } }, '/')
  assert.match(home, /Review pull requests with AI and static analysis/)
  assert.ok(!hrefs(home).some(href => ['/login', '/signup', '/dashboard'].includes(href)))
})

test('protected workspace routes still require a session', async () => {
  const App = await app()
  for (const route of ['/dashboard', '/reviews/history', '/static-analysis/history', '/account', '/admin/users']) {
    const html = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, route)
    assert.doesNotMatch(html, /aria-label="Main navigation"|Saved review activity|Review History/, route)
  }
})

test('homepage copy is honest: example data is labelled, integrations are conditional, no invented metrics or academic terms', async () => {
  const App = await app()
  const home = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/')
  assert.match(home, /Illustrative example/)
  assert.match(home, /<div class="preview-window" inert="">/)
  assert.match(home, /when enabled by your administrator/)
  assert.match(home, /not merge approvals|never an automatic approval/)
  assert.doesNotMatch(home, /capstone|master[’']s|thesis|milestone|benchmark|dissertation/i)
  assert.doesNotMatch(home, /\d+\s?%|\d+x faster|trusted by|customers|testimonial/i)
  assert.doesNotMatch(home, /krenares|ai-pr-review-test-cases/i)
  for (const id of ['features', 'how-it-works']) assert.match(home, new RegExp(`id="${id}"`))
})

test('the mobile menu is a labelled disclosure with section links and account actions', async () => {
  const h = hookHarness()
  const anonymous = { state: { status: 'anonymous' }, user: null, isAdmin: false }
  const module = await loadFrontend('pages/LandingPage.tsx', () => assert.fail('No network'), h.hooks,
    { 'src:auth/AuthContext.tsx': { useAuth: () => anonymous } }, { document: { title: '' } })
  const draw = () => { h.reset(); return module.default() }
  let tree = draw()
  const toggle = () => element(tree, n => n.type === 'button' && n.props['aria-controls'] === 'landing-mobile-menu')
  assert.equal(toggle().props['aria-expanded'], false)
  assert.equal(toggle().props['aria-label'], 'Open menu')
  assert.equal(element(tree, n => n.props?.id === 'landing-mobile-menu'), null)
  toggle().props.onClick(); tree = draw()
  assert.equal(toggle().props['aria-expanded'], true)
  const menu = renderFrontend(() => element(tree, n => n.props?.id === 'landing-mobile-menu'))
  assert.match(menu, /href="#features"/); assert.match(menu, /href="\/signup"/); assert.match(menu, /href="\/login"/)
  h.unmount()
})
