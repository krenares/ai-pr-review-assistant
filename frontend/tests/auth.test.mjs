import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend, signedInAuth } from './helpers/renderFrontend.mjs'

const REAL_AUTH = { 'src:auth/AuthContext.tsx': null }
const settle = () => new Promise(resolve => setTimeout(resolve, 0))
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const user = (role = 'user', extra = {}) => ({ id: '00000000-0000-4000-8000-0000000000c3', email: 'member@example.com', display_name: 'Member Person',
  role, status: 'active', created_at: '2026-11-01T00:00:00Z', ...extra })

test('requests send the session cookie and add the CSRF header only to mutations', async () => {
  const calls = []
  const http = await loadFrontend('api/http.ts', async (url, init) => { calls.push([url, init]); return json({}) })
  await http.apiFetch('http://127.0.0.1:8000/api/reviews', { method: 'GET', headers: { Accept: 'application/json' } })
  http.setCsrfToken('t'.repeat(43))
  await http.apiFetch('http://127.0.0.1:8000/api/reviews', { method: 'GET' })
  await http.apiFetch('http://127.0.0.1:8000/api/account/profile', { method: 'POST', headers: { 'Content-Type': 'application/json' } })
  assert.ok(calls.every(([, init]) => init.credentials === 'include'))
  assert.equal(calls[0][1].headers['X-CSRF-Token'], undefined)
  assert.equal(calls[1][1].headers['X-CSRF-Token'], undefined)
  assert.equal(calls[2][1].headers['X-CSRF-Token'], 't'.repeat(43))
  assert.equal(calls[2][1].headers['Content-Type'], 'application/json')
})

test('a 401 from protected data ends the client session, but sign-in responses do not', async () => {
  let ended = 0
  const http = await loadFrontend('api/http.ts', async () => json({ detail: 'Sign in to continue.' }, 401))
  http.setUnauthorizedHandler(() => { ended++ })
  await http.apiFetch('http://127.0.0.1:8000/api/auth/login', { method: 'POST' })
  await http.apiFetch('http://127.0.0.1:8000/api/auth/session')
  assert.equal(ended, 0)
  await http.apiFetch('http://127.0.0.1:8000/api/reviews')
  assert.equal(ended, 1)
})

test('sign-in stores the CSRF token in memory and server errors are sanitized', async () => {
  const calls = []
  const api = await loadFrontend('api/auth.ts', async (url, init) => {
    calls.push([url, init])
    if (url.endsWith('/api/auth/login')) return json({ user: user(), csrf_token: 'k'.repeat(43) })
    return json({ message: 'ok' })
  })
  assert.equal((await api.login('member@example.com', 'synthetic-passphrase')).email, 'member@example.com')
  assert.equal(JSON.parse(calls[0][1].body).email, 'member@example.com')
  await api.revokeOtherSessions()
  assert.equal(calls[1][1].headers['X-CSRF-Token'], 'k'.repeat(43))
  for (const [body, status, expected] of [[{ detail: 'private-server-detail' }, 503, /temporarily unavailable/], [{ detail: 'x'.repeat(500) }, 400, /could not be completed/],
    [{ detail: 'Invalid email or password.' }, 401, /Invalid email or password/], ['not json', 500, /Something went wrong|temporarily/]]) {
    const failing = await loadFrontend('api/auth.ts', async () => new Response(typeof body === 'string' ? body : JSON.stringify(body), { status }))
    await assert.rejects(failing.login('a@example.com', 'synthetic-passphrase'), error => expected.test(error.message) && !error.message.includes('private-'))
  }
  const offline = await loadFrontend('api/auth.ts', async () => { throw new Error('private-network-detail') })
  await assert.rejects(offline.fetchSession(), error => error.status === 0 && !error.message.includes('private-'))
  const malformed = await loadFrontend('api/auth.ts', async () => json({ user: { id: 'not-a-uuid' }, csrf_token: 'x' }))
  await assert.rejects(malformed.fetchSession(), /unexpected response/)
})

test('post-login redirects accept only same-app relative paths', async () => {
  const { safeNextPath } = await loadFrontend('api/auth.ts')
  for (const unsafe of [null, '', 'https://evil.example', '//evil.example', '/\\evil.example', 'javascript:alert(1)', '/login', '/signup?x=1', '/reset-password#token=a', '/ok\u0000'])
    assert.equal(safeNextPath(unsafe), '/dashboard', String(unsafe))
  assert.equal(safeNextPath('/reviews/history?offset=10'), '/reviews/history?offset=10')
  assert.equal(safeNextPath('/static-analysis/history/abc'), '/static-analysis/history/abc')
})

test('protected routes never render workspace data before a session is confirmed', async () => {
  const { default: App } = await loadFrontend('App.tsx', undefined, null, REAL_AUTH)
  const loading = renderFrontend(App, { initialAuth: { status: 'loading' } }, '/reviews/history')
  assert.match(loading, /Checking your session/); assert.doesNotMatch(loading, /Main navigation|Review History/)
  const anonymous = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/reviews/history')
  assert.doesNotMatch(anonymous, /Main navigation|Saved review|Review History/)
  const unavailable = renderFrontend(App, { initialAuth: { status: 'unavailable', message: 'Account services are temporarily unavailable.' } }, '/dashboard')
  assert.match(unavailable, /Sign-in is unavailable/); assert.match(unavailable, /role="alert"/); assert.doesNotMatch(unavailable, /Main navigation/)
})

test('members get a private workspace without admin-only analysis, comments or user management', async () => {
  const { default: App } = await loadFrontend('App.tsx', undefined, null, REAL_AUTH)
  const member = { status: 'authenticated', user: user('user') }
  const dashboard = renderFrontend(App, { initialAuth: member }, '/reviews/history')
  assert.match(dashboard, /aria-label="Main navigation"/)
  assert.doesNotMatch(dashboard, /aria-label="New Review"|aria-label="Users"|topbar-new/)
  assert.match(dashboard, /aria-label="Account menu for Member Person"/)
  for (const route of ['/reviews/new', '/admin/users', '/reviews/history/00000000-0000-0000-0000-000000000001/github-comments'])
    assert.match(renderFrontend(App, { initialAuth: member }, route), /Administrator access required/, route)
  const scans = renderFrontend(App, { initialAuth: member }, '/static-analysis')
  assert.match(scans, /Scans are run by administrators/); assert.doesNotMatch(scans, /Run Static Analysis/)
  const admin = renderFrontend(App, { initialAuth: { status: 'authenticated', user: user('admin') } }, '/dashboard')
  assert.match(admin, /aria-label="New Review"/); assert.match(admin, /aria-label="Users"/); assert.match(admin, /topbar-new/)
})

test('sign-in and request-access pages are accessible, autocomplete-aware and never prefilled', async () => {
  const { default: App } = await loadFrontend('App.tsx', undefined, null, REAL_AUTH)
  const login = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/login?next=%2Freviews%2Fhistory')
  assert.match(login, /<h1 id="auth-title">Sign in<\/h1>/)
  assert.match(login, /for="login-email"/); assert.match(login, /autoComplete="username"|autocomplete="username"/i)
  assert.match(login, /autocomplete="current-password"/i); assert.match(login, /type="password"/)
  assert.match(login, /href="\/signup"/); assert.doesNotMatch(login, /value="[^"]+"[^>]*type="password"/)
  assert.match(login, /Show password/)
  const signup = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/signup')
  assert.match(signup, /Request access/); assert.match(signup, /administrator reviews every new account/i)
  assert.equal((signup.match(/autocomplete="new-password"/gi) || []).length, 2)
  assert.doesNotMatch(renderFrontend(App, { initialAuth: { status: 'authenticated', user: user() } }, '/login'), /auth-title/)
})

test('request access validates locally before sending anything', async () => {
  const calls = [], h = hookHarness()
  const module = await loadFrontend('pages/SignupPage.tsx', async (url, init) => { calls.push([url, init]); return json({ message: 'Request received.' }, 202) }, h.hooks)
  const draw = () => { h.reset(); return module.default() }
  let tree = draw()
  const field = id => element(tree, n => n.props?.id === id)
  const passwordField = id => element(tree, n => typeof n.type === 'function' && n.props?.id === id)
  field('signup-name').props.onChange({ target: { value: 'New Person' } }); tree = draw()
  field('signup-email').props.onChange({ target: { value: 'new@example.com' } }); tree = draw()
  passwordField('signup-password').props.onChange('synthetic-passphrase-1'); tree = draw()
  passwordField('signup-confirm').props.onChange('different-passphrase-2'); tree = draw()
  await element(tree, n => n.type === 'form').props.onSubmit({ preventDefault() {} }); tree = draw()
  assert.equal(calls.length, 0)
  assert.match(renderFrontend(() => tree), /The passwords do not match/)
  passwordField('signup-confirm').props.onChange('synthetic-passphrase-1'); tree = draw()
  await element(tree, n => n.type === 'form').props.onSubmit({ preventDefault() {} }); await settle(); tree = draw()
  assert.equal(calls.length, 1)
  assert.deepEqual(JSON.parse(calls[0][1].body), { email: 'new@example.com', display_name: 'New Person', password: 'synthetic-passphrase-1' })
  assert.match(renderFrontend(() => tree), /Request received/)
})

test('reset links read the token from the fragment and are useless without it', async () => {
  const { default: App } = await loadFrontend('App.tsx', undefined, null, REAL_AUTH)
  const withToken = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/reset-password#token=' + 'r'.repeat(43))
  assert.match(withToken, /Choose a new password/); assert.doesNotMatch(withToken, /rrrrrrrrrr/)
  const without = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/reset-password')
  assert.match(without, /Reset link required/); assert.doesNotMatch(without, /type="password"/)
})

test('admins approve pending accounts first and confirm destructive changes without reading review data', async () => {
  const calls = [], h = hookHarness()
  const pending = user('user', { id: '00000000-0000-4000-8000-0000000000d4', email: 'applicant@example.com', display_name: 'Applicant', status: 'pending', approved_at: null, last_login_at: null })
  const active = user('user', { approved_at: '2026-11-02T00:00:00Z', last_login_at: null })
  const module = await loadFrontend('components/AccountManager.tsx', async (url, init) => {
    calls.push([url, init.method])
    if (url.endsWith('/api/admin/users')) return json([pending, active])
    if (url.endsWith('/approve')) return json({ ...pending, status: 'active', approved_at: '2026-11-29T00:00:00Z' })
    if (url.endsWith('/deactivate')) return json({ ...active, status: 'deactivated' })
    return json({}, 404)
  }, h.hooks)
  const draw = () => { h.reset(); return module.default({}) }
  draw(); await settle(); let tree = draw()
  let html = renderFrontend(() => tree)
  assert.match(html, /Applicant/); assert.doesNotMatch(html, /Member Person/)
  const button = label => element(tree, n => n.type === 'button' && [n.props.children].flat().join('') === label)
  button('Approve').props.onClick(); await settle(); await settle(); tree = draw()
  assert.ok(calls.some(([url, method]) => url.endsWith(`/${pending.id}/approve`) && method === 'POST'))
  await settle(); tree = draw()  // The list reloads after a change.
  assert.match(renderFrontend(() => tree), /Applicant is now active/)
  element(tree, n => n.props?.role === 'tab' && [n.props.children].flat().join('').startsWith('Active')).props.onClick(); tree = draw()
  button('Deactivate').props.onClick(); tree = draw()
  assert.match(renderFrontend(() => tree), /All of its sessions end immediately/)
  assert.equal(calls.filter(([url]) => url.endsWith('/deactivate')).length, 0)
  button('Cancel').props.onClick(); tree = draw()
  assert.doesNotMatch(renderFrontend(() => tree), /All of its sessions end immediately/)
  assert.ok(calls.every(([url]) => url.includes('/api/admin/users')))
  h.unmount()
})

test('the account menu identifies the user and signs out through the provider', async () => {
  let signedOut = 0
  const h = hookHarness()
  const module = await loadFrontend('components/UserMenu.tsx', undefined, h.hooks, { 'src:auth/AuthContext.tsx': signedInAuth('admin', { logout: async () => { signedOut++ } }) })
  const draw = () => { h.reset(); return module.default() }
  let tree = draw()
  const trigger = element(tree, n => n.type === 'button' && n.props['aria-haspopup'] === 'menu')
  assert.equal(trigger.props['aria-label'], 'Account menu for Synthetic User')
  assert.equal(trigger.props['aria-expanded'], false)
  trigger.props.onClick(); tree = draw()
  const html = renderFrontend(() => tree)
  assert.match(html, /synthetic@example.com/); assert.match(html, /href="\/account"/); assert.match(html, /href="\/admin\/users"/)
  element(tree, n => n.type === 'button' && n.props.role === 'menuitem').props.onClick()
  await settle()
  assert.equal(signedOut, 1)
  const m = hookHarness()
  const member = await loadFrontend('components/UserMenu.tsx', undefined, m.hooks, { 'src:auth/AuthContext.tsx': signedInAuth('user') })
  const drawMember = () => { m.reset(); return member.default() }
  element(drawMember(), n => n.type === 'button' && n.props['aria-haspopup'] === 'menu').props.onClick()
  const memberHtml = renderFrontend(() => drawMember())
  assert.match(memberHtml, /href="\/account"/); assert.doesNotMatch(memberHtml, /admin\/users|Administrator/)
})

test('members are never offered admin-only actions in empty states', async () => {
  const empty = { total_saved_reviews: 0, total_saved_ai_findings: 0, recent_reviews: [], scope: 'saved_ai_reviews',
    reviews_by_provider: ['OpenAI', 'Anthropic', 'Gemini'].map(provider => ({ provider, saved_reviews: 0 })) }
  const member = await loadFrontend('pages/DashboardPage.tsx', undefined, null, { 'src:auth/AuthContext.tsx': signedInAuth('user') })
  const html = renderFrontend(member.DashboardOverview, { state: { status: 'ready', data: empty }, onRetry() {} })
  assert.match(html, /No saved reviews yet/); assert.doesNotMatch(html, /href="\/reviews\/new"/)
  const page = renderFrontend(member.default, {})
  assert.doesNotMatch(page, /href="\/reviews\/new"|href="\/static-analysis"/); assert.match(page, /href="\/static-analysis\/history"/)
})
