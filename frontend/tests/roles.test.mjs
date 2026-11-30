import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend, signedInAuth } from './helpers/renderFrontend.mjs'

const REAL_AUTH = { 'src:auth/AuthContext.tsx': null }
const plain = value => JSON.parse(JSON.stringify(value))  // Values from the VM realm have different prototypes.
const settle = () => new Promise(resolve => setTimeout(resolve, 0))
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const account = (role, extra = {}) => ({ id: role === 'admin' ? '00000000-0000-4000-8000-0000000000a1' : '00000000-0000-4000-8000-0000000000c3',
  email: `${role}@example.com`, display_name: role === 'admin' ? 'Avery Admin' : 'Morgan Member', role, status: 'active',
  created_at: '2026-11-01T00:00:00Z', approved_at: '2026-11-01T00:00:00Z', last_login_at: null, ...extra })
const summary = (extra = {}) => ({ total: 4, active: 2, pending: 1, deactivated: 1, rejected: 0, active_admins: 1, signed_in_last_7_days: 1, ...extra })

test('administrators get Administration and My Workspace navigation; members keep the simple navigation', async () => {
  const { navigationFor, homePathFor } = await loadFrontend('navigation.ts')
  const admin = navigationFor(true), member = navigationFor(false)
  assert.deepEqual(plain([...new Set(admin.map(item => item.group))]), ['Administration', 'My Workspace'])
  assert.deepEqual(plain(admin.slice(0, 3).map(item => [item.to, item.title])), [['/admin', 'Admin Dashboard'], ['/admin/users', 'Users'], ['/dashboard', 'My Dashboard']])
  assert.ok(!member.some(item => item.to.startsWith('/admin') || item.to === '/reviews/new'))
  assert.equal(member[0].title, 'Dashboard')
  assert.equal(homePathFor('admin'), '/admin'); assert.equal(homePathFor('user'), '/dashboard'); assert.equal(homePathFor(undefined), '/dashboard')
})

async function signIn(role, next = null) {
  const navigations = [], h = hookHarness()
  const module = await loadFrontend('pages/LoginPage.tsx', () => assert.fail('No network'), h.hooks, {
    'src:auth/AuthContext.tsx': { useAuth: () => ({ state: { status: 'anonymous' }, login: async () => account(role) }) },
    'react-router': { useNavigate: () => (to, options) => navigations.push([to, options]), useLocation: () => ({ state: null }),
      useSearchParams: () => [new URLSearchParams(next ? { next } : {})] },
  })
  const draw = () => { h.reset(); return module.default() }
  let tree = draw()
  element(tree, n => n.props?.id === 'login-email').props.onChange({ target: { value: `${role}@example.com` } }); tree = draw()
  element(tree, n => typeof n.type === 'function' && n.props?.id === 'login-password').props.onChange('synthetic-passphrase'); tree = draw()
  await element(tree, n => n.type === 'form').props.onSubmit({ preventDefault() {} })
  return navigations
}

test('after sign-in administrators land on the Admin Dashboard and members on their own dashboard', async () => {
  assert.deepEqual(plain((await signIn('admin'))[0]), ['/admin', { replace: true }])
  assert.deepEqual(plain((await signIn('user'))[0]), ['/dashboard', { replace: true }])
  assert.equal((await signIn('admin', '/reviews/history?offset=10'))[0][0], '/reviews/history?offset=10')
  assert.equal((await signIn('admin', '//evil.example'))[0][0], '/admin')
  assert.equal((await signIn('user', 'https://evil.example'))[0][0], '/dashboard')
})

test('the Admin Dashboard is administrator-only and the personal dashboard stays available as My Dashboard', async () => {
  const { default: App } = await loadFrontend('App.tsx', () => assert.fail('No network while rendering'), null, REAL_AUTH)
  const admin = { status: 'authenticated', user: account('admin') }, member = { status: 'authenticated', user: account('user') }
  const adminHome = renderFrontend(App, { initialAuth: admin }, '/admin')
  assert.match(adminHome, /<h1[^>]*>Admin Dashboard<\/h1>/)
  assert.match(adminHome, /<p class="nav-label sidebar-label">Administration<\/p>/)
  assert.match(adminHome, /<p class="nav-label sidebar-label">My Workspace<\/p>/)
  assert.match(adminHome, /aria-label="My Dashboard"[^>]*href="\/dashboard"|href="\/dashboard"[^>]*aria-label="My Dashboard"/)
  assert.match(renderFrontend(App, { initialAuth: admin }, '/dashboard'), /<h1[^>]*>My Dashboard<\/h1>/)
  const memberAdmin = renderFrontend(App, { initialAuth: member }, '/admin')
  assert.match(memberAdmin, /Administrator access required/)
  assert.match(memberAdmin, /<h1[^>]*>Admin Dashboard<\/h1>/); assert.doesNotMatch(memberAdmin, /Page not found/)
  assert.doesNotMatch(memberAdmin, /Administration|My Workspace|Admin Dashboard<\/span>/)
  assert.match(renderFrontend(App, { initialAuth: member }, '/dashboard'), /<h1[^>]*>Dashboard<\/h1>/)
  const landing = renderFrontend(App, { initialAuth: admin }, '/')
  assert.match(landing, /href="\/admin"[^>]*>Go to Dashboard/)
  assert.match(renderFrontend(App, { initialAuth: member }, '/'), /href="\/dashboard"[^>]*>Go to Dashboard/)
})

test('Admin Dashboard numbers come from the server summary, never hardcoded values', async () => {
  for (const data of [summary(), summary({ total: 27, active: 19, pending: 0, deactivated: 6, rejected: 2, active_admins: 3, signed_in_last_7_days: 11 })]) {
    const calls = [], h = hookHarness()
    const module = await loadFrontend('pages/AdminDashboardPage.tsx', async (url, init) => { calls.push([url, init.method]); return json(data) }, h.hooks)
    const draw = () => { h.reset(); return module.default() }
    draw(); await settle(); const tree = draw()
    const overview = element(tree, n => n.props?.summary)
    assert.deepEqual(plain(overview.props.summary), data)
    const html = renderFrontend(module.AdminOverview, { summary: data })
    for (const value of [data.total, data.active, data.pending, data.deactivated]) assert.match(html, new RegExp(`metric-value">${value}<`))
    assert.equal((html.match(/admin-stat--attention/g) || []).length, data.pending > 0 ? 1 : 0)
    assert.match(renderFrontend(() => tree), data.pending > 0 ? /1 access request is waiting for approval/ : /Access requests &amp; accounts/)
    assert.deepEqual(plain(calls[0]), ['http://127.0.0.1:8000/api/admin/summary', 'GET'])
    // Only read-only administration endpoints are used; no review or scan data is requested.
    assert.ok(calls.every(([url, method]) => method === 'GET' && /\/api\/admin\/(summary|users)$/.test(url)), JSON.stringify(calls))
    h.unmount()
  }
})

test('account management approves requests, confirms role changes and refreshes the dashboard summary', async () => {
  const calls = [], h = hookHarness()
  let changed = 0
  const pending = account('user', { id: '00000000-0000-4000-8000-0000000000d4', display_name: 'Pat Pending', status: 'pending', approved_at: null })
  const member = account('user')
  const module = await loadFrontend('components/AccountManager.tsx', async (url, init) => {
    calls.push([url.replace('http://127.0.0.1:8000', ''), init.method, init.body ?? null])
    if (url.endsWith('/api/admin/users')) return json([pending, member])
    if (url.endsWith('/approve')) return json({ ...pending, status: 'active' })
    if (url.endsWith('/role')) return json({ ...member, role: 'admin' })
    return json({}, 404)
  }, h.hooks, { 'src:auth/AuthContext.tsx': signedInAuth('admin') })
  const draw = () => { h.reset(); return module.default({ onChanged: () => { changed++ } }) }
  draw(); await settle(); let tree = draw()
  const button = label => element(tree, n => n.type === 'button' && [n.props.children].flat().join('') === label)
  button('Approve').props.onClick(); await settle(); await settle(); tree = draw(); await settle(); tree = draw()
  assert.equal(changed, 1)
  element(tree, n => n.props?.role === 'tab' && [n.props.children].flat().join('').startsWith('Active')).props.onClick(); tree = draw()
  button('Make administrator').props.onClick(); tree = draw()
  assert.match(renderFrontend(() => tree), /Change this account’s role\?/)
  assert.ok(!calls.some(([url]) => url.endsWith('/role')), 'no role change before confirmation')
  button('Confirm').props.onClick(); await settle(); await settle(); tree = draw()
  const role = calls.find(([url]) => url.endsWith(`/${member.id}/role`))
  assert.deepEqual([role[1], JSON.parse(role[2])], ['POST', { role: 'admin' }])
  assert.equal(changed, 2)
  assert.ok(calls.every(([url]) => url.startsWith('/api/admin/users')), 'account management never requests review data')
  h.unmount()
})
