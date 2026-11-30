import assert from 'node:assert/strict'
import test from 'node:test'
import { element, hookHarness, loadFrontend, renderFrontend, signedInAuth } from './helpers/renderFrontend.mjs'

const REAL_AUTH = { 'src:auth/AuthContext.tsx': null }
const settle = () => new Promise(resolve => setTimeout(resolve, 0))
const flush = async () => { for (let i = 0; i < 6; i++) await settle() }
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const SESSION_A = '00000000-0000-4000-8000-00000000000a'
const SESSION_B = '00000000-0000-4000-8000-00000000000b'
const AUTHORIZE = 'https://github.com/login/oauth/authorize?client_id=Iv1.synthetic&state=' + 's'.repeat(43) + '&code_challenge=' + 'c'.repeat(43) + '&code_challenge_method=S256'
const text = node => [node.props.children].flat(Infinity).filter(part => typeof part === 'string').join('')
const button = (tree, label) => element(tree, n => n.type === 'button' && text(n) === label)

test('account API calls send exactly the expected data and validate responses', async () => {
  const calls = []
  const responses = {
    '/api/auth/verify-email': json({ status: 'email_changed', message: 'Email address changed.' }),
    '/api/auth/verify-email/resend': json({ message: 'If that address…' }, 202),
    '/api/auth/password-reset/request': json({ message: 'If that address…' }, 202),
    '/api/account/email': json({ message: 'Check the new address.', delivery: 'sent' }),
    [`/api/account/sessions/${SESSION_A}/revoke`]: json({ message: 'Session signed out.' }),
    '/api/account/sessions/revoke-all': json({ message: 'Signed out of 2 sessions, including this one.' }),
  }
  const api = await loadFrontend('api/auth.ts', async (url, init) => {
    calls.push([url.replace('http://127.0.0.1:8000', ''), init])
    return responses[url.replace('http://127.0.0.1:8000', '')] ?? json({}, 404)
  })
  const http = await loadFrontend('api/http.ts')
  assert.equal((await api.verifyEmail('t'.repeat(43))).status, 'email_changed')
  assert.deepEqual(JSON.parse(calls[0][1].body), { token: 't'.repeat(43) })
  await api.resendVerification('a@example.com')
  await api.requestPasswordReset('a@example.com')
  assert.deepEqual(calls.slice(1).map(([, init]) => JSON.parse(init.body)), [{ email: 'a@example.com' }, { email: 'a@example.com' }])
  assert.deepEqual(await api.changeEmail('new@example.com', 'synthetic-passphrase'), { message: 'Check the new address.', delivery: 'sent' })
  assert.deepEqual(JSON.parse(calls[3][1].body), { new_email: 'new@example.com', current_password: 'synthetic-passphrase' })
  assert.equal(await api.revokeSession(SESSION_A), 'Session signed out.')
  await assert.rejects(api.revokeSession('../../admin'), /Invalid session/)
  assert.equal(calls.length, 5)  // The malformed id never reached the network.
  assert.match(await api.revokeAllSessions(), /including this one/)
  assert.ok(http)
})

test('session, email-status and reset responses are validated, including emailed resets without a token', async () => {
  const api = await loadFrontend('api/auth.ts', async url => {
    if (url.endsWith('/api/account/sessions')) return json([{ id: SESSION_A, created_at: '2026-11-30T00:00:00Z', last_seen_at: '2026-11-30T00:00:00Z',
      expires_at: '2026-12-07T00:00:00Z', current: true, device: 'Chrome on macOS' }])
    if (url.endsWith('/api/account/email')) return json({ email: 'a@example.com', verified: true, pending_email: null, available: true })
    if (url.endsWith('/password-reset')) return json({ reset_token: null, expires_at: '2026-11-30T00:30:00Z', notification: 'sent' })
    return json({}, 404)
  })
  assert.equal((await api.fetchSessions())[0].device, 'Chrome on macOS')
  assert.equal((await api.fetchEmailStatus()).verified, true)
  assert.deepEqual(await api.issuePasswordReset(SESSION_A), { reset_token: null, expires_at: '2026-11-30T00:30:00Z', notification: 'sent' })
  const bad = await loadFrontend('api/auth.ts', async () => json({ email: 'a@example.com', verified: 'yes', pending_email: null, available: true }))
  await assert.rejects(bad.fetchEmailStatus(), /unexpected response/)
  const noDelivery = await loadFrontend('api/auth.ts', async () => json({ reset_token: 'x'.repeat(43), expires_at: '2026-11-30T00:30:00Z' }))
  await assert.rejects(noDelivery.issuePasswordReset(SESSION_A), /unexpected response/)
})

test('only GitHub’s own authorization endpoint is ever followed', async () => {
  const github = await loadFrontend('api/github.ts', async () => json({ authorization_url: AUTHORIZE }))
  assert.ok(github.isGitHubAuthorizationUrl(AUTHORIZE))
  for (const unsafe of ['http://github.com/login/oauth/authorize?state=x&code_challenge_method=S256', 'https://github.com.evil.example/login/oauth/authorize?state=x&code_challenge_method=S256',
    'https://evil.example/login/oauth/authorize?state=x&code_challenge_method=S256', 'javascript:alert(1)',AUTHORIZE.replace('https://github.com','https://user@github.com'),AUTHORIZE+'#fragment',AUTHORIZE+'&state=second-state', 'https://github.com/login/oauth/authorize?state=x',
    'https://github.com/login/oauth/authorize?code_challenge_method=S256', 'https://user@github.com/login/oauth/authorize?state=x&code_challenge_method=S256x', null])
    assert.equal(github.isGitHubAuthorizationUrl(unsafe), false, String(unsafe))
  assert.equal(await github.startGitHubConnection('synthetic-passphrase'), AUTHORIZE)
  const evil = await loadFrontend('api/github.ts', async () => json({ authorization_url: 'https://evil.example/phish' }))
  await assert.rejects(evil.startGitHubConnection('synthetic-passphrase'), /unexpected response/)
})

test('GitHub connection and repository responses are validated', async () => {
  const ok = await loadFrontend('api/github.ts', async url => url.endsWith('/repositories')
    ? json([{ full_name: 'octo/app', private: true, html_url: 'https://github.com/octo/app', updated_at: null }])
    : json({ configured: true, available: true, connected: true, login: 'octo-dev', scopes: [], connected_at: '2026-11-30T00:00:00Z' }))
  assert.equal((await ok.fetchGitHubConnection()).login, 'octo-dev')
  assert.equal((await ok.fetchGitHubRepositories())[0].full_name, 'octo/app')
  for (const body of [{ configured: true, available: true, connected: true, login: '<img src=x>', scopes: [], connected_at: null },
    { configured: true, available: true, connected: true, login: 'octo', scopes: 'repo', connected_at: null }]) {
    const bad = await loadFrontend('api/github.ts', async () => json(body))
    await assert.rejects(bad.fetchGitHubConnection(), /unexpected response/)
  }
  const spoofed = await loadFrontend('api/github.ts', async () => json([{ full_name: 'octo/app', private: false, html_url: 'https://evil.example/octo/app', updated_at: null }]))
  await assert.rejects(spoofed.fetchGitHubRepositories(), /unexpected response/)
  const failure = await loadFrontend('api/github.ts', async () => json({ detail: 'The current password is incorrect.' }, 400))
  await assert.rejects(failure.disconnectGitHub('wrong'), /current password is incorrect/)
})

test('public pages: verification needs a click, tokens leave the URL, and new paths are never post-login targets', async () => {
  const { default: App } = await loadFrontend('App.tsx', undefined, null, REAL_AUTH)
  const withToken = renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/verify-email#token=' + 'v'.repeat(43))
  assert.match(withToken, /Confirm your email address/); assert.doesNotMatch(withToken, /vvvvvvvvvv/)
  assert.match(renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/verify-email'), /Send verification link/)
  assert.match(renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/forgot-password'), /Email me a reset link/)
  assert.match(renderFrontend(App, { initialAuth: { status: 'anonymous' } }, '/login'), /href="\/forgot-password"/)
  const { safeNextPath } = await loadFrontend('api/auth.ts')
  for (const path of ['/verify-email', '/verify-email#token=x', '/forgot-password?x=1']) assert.equal(safeNextPath(path), '/dashboard')

  const calls = [], h = hookHarness()
  const page = await loadFrontend('pages/VerifyEmailPage.tsx', async (url, init) => { calls.push([url, init]); return json({ status: 'verified', message: 'Email verified.' }) }, h.hooks,
    { 'react-router': { useLocation: () => ({ hash: '#token=' + 'v'.repeat(43), pathname: '/verify-email' }), useNavigate: () => () => {} } })
  const draw = () => { h.reset(); return page.default() }
  let tree = draw()
  assert.equal(calls.length, 0)  // Link scanners that load the page cannot verify.
  button(tree, 'Confirm email address').props.onClick(); await flush(); tree = draw()
  assert.equal(calls.length, 1)
  assert.deepEqual(JSON.parse(calls[0][1].body), { token: 'v'.repeat(43) })
  assert.match(renderFrontend(() => tree), /Email verified/)
})

function accountPage(fetch, { search = '', refresh = () => {}, assign = () => {}, navigate = () => {} } = {}) {
  const h = hookHarness()
  return loadFrontend('pages/AccountPage.tsx', fetch, h.hooks, {
    'src:auth/AuthContext.tsx': signedInAuth('user', { refresh }),
    'react-router': { useNavigate: () => navigate, useSearchParams: () => [new URLSearchParams(search), () => {}] },
  }, { window: { setTimeout, clearTimeout, location: { assign } } }).then(module => {
    const draw = () => { h.reset(); return module.default() }
    return { draw, h }
  })
}

const sessions = [
  { id: SESSION_A, created_at: '2026-11-30T00:00:00Z', last_seen_at: '2026-11-30T00:00:00Z', expires_at: '2026-12-07T00:00:00Z', current: true, device: 'Chrome on macOS' },
  { id: SESSION_B, created_at: '2026-11-29T00:00:00Z', last_seen_at: '2026-11-29T00:00:00Z', expires_at: '2026-12-06T00:00:00Z', current: false, device: null },
]
const emailStatus = { email: 'synthetic@example.com', verified: true, pending_email: null, available: true }

test('account settings list devices and sign out one session or the current device', async () => {
  const calls = []; let refreshed = 0
  const { draw, h } = await accountPage(async (url, init) => {
    calls.push([url, init?.method])
    if (url.endsWith('/api/account/sessions')) return json(sessions)
    if (url.endsWith('/api/account/email')) return json(emailStatus)
    if (url.endsWith('/api/github/connection')) return json({ configured: false, available: true, connected: false, login: null, scopes: [], connected_at: null })
    if (url.includes('/revoke')) return json({ message: 'Session signed out.' })
    return json({}, 404)
  }, { refresh: () => { refreshed++ } })
  draw(); await flush(); let tree = draw()
  const html = renderFrontend(() => tree)
  assert.match(html, /Chrome on macOS/); assert.match(html, /Browser details unavailable/); assert.match(html, /This device/)
  assert.match(html, /not configured on this server/)
  element(tree, n => n.type === 'button' && n.props['aria-label'] === 'Sign out Browser details unavailable').props.onClick(); await flush(); draw(); await flush(); tree = draw()
  assert.ok(calls.some(([url, method]) => url.endsWith(`/sessions/${SESSION_B}/revoke`) && method === 'POST'))
  assert.equal(refreshed, 0)
  element(tree, n => n.type === 'button' && n.props['aria-label'] === 'Sign out this device').props.onClick(); await settle()
  assert.equal(refreshed, 1)  // The app re-checks its session after signing out this device.
  h.unmount()
})

test('sign out everywhere is confirmed first', async () => {
  const calls = []; let refreshed = 0
  const { draw } = await accountPage(async (url, init) => {
    calls.push(url)
    if (url.endsWith('/api/account/sessions')) return json(sessions)
    if (url.endsWith('/api/account/email')) return json(emailStatus)
    if (url.endsWith('/api/github/connection')) return json({ configured: true, available: true, connected: false, login: null, scopes: [], connected_at: null })
    if (url.endsWith('/revoke-all')) return json({ message: 'Signed out.' })
    return json({}, 404)
  }, { refresh: () => { refreshed++ } })
  draw(); await flush(); let tree = draw()
  button(tree, 'Sign out everywhere').props.onClick(); tree = draw()
  assert.ok(!calls.some(url => url.endsWith('/revoke-all')))
  assert.match(renderFrontend(() => tree), /including this one\?/)
  const confirm = element(tree, n => n.type === 'button' && text(n) === 'Sign out everywhere' && n.props.className.includes('danger-button'))
  confirm.props.onClick(); await settle()
  assert.ok(calls.some(url => url.endsWith('/revoke-all')))
  assert.equal(refreshed, 1)
})

test('connecting GitHub re-asks for the password and only navigates to GitHub', async () => {
  const calls = [], navigations = []
  const { draw } = await accountPage(async (url, init) => {
    calls.push([url, init])
    if (url.endsWith('/api/account/sessions')) return json(sessions)
    if (url.endsWith('/api/account/email')) return json(emailStatus)
    if (url.endsWith('/api/github/connection')) return json({ configured: true, available: true, connected: false, login: null, scopes: [], connected_at: null })
    if (url.endsWith('/api/github/oauth/start')) return json({ authorization_url: AUTHORIZE })
    return json({}, 404)
  }, { assign: url => navigations.push(url) })
  draw(); await flush(); let tree = draw()
  button(tree, 'Connect GitHub').props.onClick(); tree = draw()
  assert.ok(!calls.some(([url]) => url.endsWith('/api/github/oauth/start')))  // Nothing starts before the password is given.
  const confirm = element(tree, n => typeof n.type === 'function' && n.props?.id === 'github-connect-password')
  await confirm.props.onConfirm('synthetic-passphrase'); await settle()
  const start = calls.find(([url]) => url.endsWith('/api/github/oauth/start'))
  assert.deepEqual(JSON.parse(start[1].body), { current_password: 'synthetic-passphrase' })
  assert.deepEqual(navigations, [AUTHORIZE])
})

test('the callback outcome is shown from a fixed vocabulary and the URL is cleaned', async () => {
  const navigations = []
  const { draw, h } = await accountPage(async url => {
    if (url.endsWith('/api/account/sessions')) return json(sessions)
    if (url.endsWith('/api/account/email')) return json(emailStatus)
    return json({ configured: true, available: true, connected: true, login: 'octo-dev', scopes: [], connected_at: '2026-11-30T00:00:00Z' })
  }, { search: 'github=<script>alert(1)</script>', navigate: target => navigations.push(target) })
  draw(); await flush(); let tree = draw()
  const html = renderFrontend(() => tree)
  assert.match(html, /GitHub did not complete the connection/); assert.doesNotMatch(html, /<script>alert/)
  assert.deepEqual(JSON.parse(JSON.stringify(navigations)), [{ pathname: '/account', hash: '#github' }])
  assert.match(html, /@octo-dev/); assert.match(html, /Set by the GitHub App installation/)
  h.unmount()
})

test('disconnecting GitHub and changing email both require the current password', async () => {
  const calls = []
  const { draw } = await accountPage(async (url, init) => {
    calls.push([url, init])
    if (url.endsWith('/api/account/sessions')) return json(sessions)
    if (url.endsWith('/api/account/email') && init?.method === 'POST') return json({ message: 'Check the new address for a confirmation link.', delivery: 'sent' })
    if (url.endsWith('/api/account/email')) return json({ ...emailStatus, pending_email: 'pending@example.com' })
    if (url.endsWith('/api/github/connection')) return json({ configured: true, available: true, connected: true, login: 'octo-dev', scopes: ['repo'], connected_at: null })
    if (url.endsWith('/disconnect')) return json({ message: 'GitHub disconnected.', revoked_on_github: true })
    return json({}, 404)
  })
  draw(); await flush(); let tree = draw()
  assert.match(renderFrontend(() => tree), /Waiting for confirmation of <strong>pending@example.com<\/strong>/)
  button(tree, 'Disconnect').props.onClick(); tree = draw()
  assert.ok(!calls.some(([url]) => url.endsWith('/disconnect')))
  await element(tree, n => typeof n.type === 'function' && n.props?.id === 'github-disconnect-password').props.onConfirm('synthetic-passphrase'); await flush(); tree = draw()
  assert.deepEqual(JSON.parse(calls.find(([url]) => url.endsWith('/disconnect'))[1].body), { current_password: 'synthetic-passphrase' })
  assert.match(renderFrontend(() => tree), /GitHub disconnected/)
  button(tree, 'Change email address').props.onClick(); tree = draw()
  element(tree, n => n.props?.id === 'account-new-email').props.onChange({ target: { value: 'new@example.com' } }); tree = draw()
  await element(tree, n => typeof n.type === 'function' && n.props?.id === 'account-email-password').props.onConfirm('synthetic-passphrase'); await flush(); draw(); await flush(); tree = draw()
  const change = calls.find(([url, init]) => url.endsWith('/api/account/email') && init?.method === 'POST')
  assert.deepEqual(JSON.parse(change[1].body), { new_email: 'new@example.com', current_password: 'synthetic-passphrase' })
  assert.match(renderFrontend(() => tree), /Check the new address/)
})

test('administrators cannot approve unverified applicants and emailed resets never show the link', async () => {
  const h = hookHarness()
  const base = { role: 'user', created_at: '2026-11-01T00:00:00Z', approved_at: null, last_login_at: null }
  const unverified = { ...base, id: '00000000-0000-4000-8000-0000000000e5', email: 'new@example.com', display_name: 'Unverified Applicant', status: 'pending', email_verified: false }
  const active = { ...base, id: '00000000-0000-4000-8000-0000000000f6', email: 'member@example.com', display_name: 'Member', status: 'active', email_verified: true }
  const module = await loadFrontend('components/AccountManager.tsx', async url => {
    if (url.endsWith('/api/admin/users')) return json([unverified, active])
    if (url.endsWith('/password-reset')) return json({ reset_token: null, expires_at: '2026-11-30T00:30:00Z', notification: 'sent' })
    if (url.includes('/api/admin/users/') && url.includes('/policy')) return json({}, 404)
    return json({}, 404)
  }, h.hooks, { './DeveloperAllowance': undefined })
  const draw = () => { h.reset(); return module.default({ initialFilter: 'all' }) }
  draw(); await flush(); let tree = draw()
  const html = renderFrontend(() => tree)
  assert.match(html, /Email unverified/)
  const approve = element(tree, n => n.type === 'button' && text(n) === 'Approve')
  assert.equal(approve.props.disabled, true)
  button(tree, 'Issue reset link').props.onClick(); tree = draw()
  element(tree, n => n.type === 'button' && text(n) === 'Confirm').props.onClick(); await settle(); await flush(); tree = draw()
  const after = renderFrontend(() => tree)
  assert.match(after, /emailed to member@example.com/); assert.doesNotMatch(after, /Single-use reset link/)
  h.unmount()
})

test('a saved connection can still be disconnected locally when server OAuth credentials are unavailable',async()=>{
  const calls=[]
  const {draw,h}=await accountPage(async(url,init)=>{
    calls.push([url,init?.method])
    if(url.endsWith('/api/account/sessions'))return json(sessions)
    if(url.endsWith('/api/account/email'))return json(emailStatus)
    if(url.endsWith('/api/github/connection'))return json({configured:false,available:true,connected:true,login:'octo-dev',scopes:[],connected_at:'2026-11-30T00:00:00Z'})
    if(url.endsWith('/disconnect'))return json({message:'GitHub disconnected here. Revoke access in your GitHub settings.',revoked_on_github:false})
    throw new Error('Unexpected request')
  })
  draw();await flush();let tree=draw()
  assert.match(renderFrontend(()=>tree),/server credentials are unavailable/)
  assert.equal(button(tree,'Show accessible repositories').props.disabled,true)
  button(tree,'Disconnect').props.onClick();tree=draw()
  const confirmation=element(tree,n=>typeof n.type==='function'&&n.props?.id==='github-disconnect-password')
  await confirmation.props.onConfirm('synthetic-passphrase');await flush();tree=draw()
  assert.ok(calls.some(([u,m])=>u.endsWith('/disconnect')&&m==='POST'))
  assert.match(renderFrontend(()=>tree),/Revoke access in your GitHub settings/);h.unmount()
})
