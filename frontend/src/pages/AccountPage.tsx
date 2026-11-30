import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import {
  asResourceError, changeEmail, changePassword, fetchEmailStatus, fetchSessions, revokeAllSessions, revokeOtherSessions, revokeSession, updateProfile,
} from '../api/auth'
import type { SessionInfo } from '../api/auth'
import {
  connectionOutcomes, disconnectGitHub, fetchGitHubConnection, fetchGitHubRepositories, isGitHubAuthorizationUrl, startGitHubConnection,
} from '../api/github'
import type { GitHubRepository } from '../api/github'
import { useAuth } from '../auth/AuthContext'
import { PASSWORD_HINT, PasswordField, passwordProblem } from '../components/AuthLayout'
import PageHeader from '../components/PageHeader'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

type Feedback = { tone: 'success' | 'error'; text: string } | null
type Busy = 'profile' | 'email' | 'password' | 'sessions' | 'logout' | 'github' | `session:${string}` | null

function FeedbackLine({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  return feedback.tone === 'error' ? <p className="pr-error" role="alert">{feedback.text}</p>
    : <p className="notice notice--info" role="status">{feedback.text}</p>
}

const message = (error: unknown, fallback: string) => error instanceof Error ? error.message : fallback

/** Re-enter the account password before a sensitive change. The value never leaves this form's state. */
export function ConfirmWithPassword({ id, prompt, submitLabel, busy, danger, onConfirm, onCancel }: {
  id: string; prompt: ReactNode; submitLabel: string; busy: boolean; danger?: boolean
  onConfirm: (password: string) => Promise<boolean>; onCancel: () => void
}) {
  const [password, setPassword] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !password) return
    if (await onConfirm(password)) setPassword('')
  }
  return <form className="auth-form reauth-form" onSubmit={submit} aria-label="Confirm with your password">
    <p className="input-help">{prompt}</p>
    <PasswordField id={id} label="Current password" value={password} onChange={setPassword} autoComplete="current-password" disabled={busy} />
    <div className="row-actions">
      <button type="submit" className={danger ? 'button-primary danger-button' : 'button-primary'} disabled={busy || !password}>{submitLabel}</button>
      <button type="button" className="button-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
    </div>
  </form>
}

function sessionName(item: SessionInfo) {
  return item.device ?? 'Browser details unavailable'
}

export default function AccountPage() {
  const { user, setUser, logout, refresh: refreshAuth } = useAuth()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const [name, setName] = useState(user?.display_name ?? '')
  const [profileFeedback, setProfileFeedback] = useState<Feedback>(null)
  const [emailOpen, setEmailOpen] = useState(false)
  const [newEmail, setNewEmail] = useState('')
  const [emailFeedback, setEmailFeedback] = useState<Feedback>(null)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [passwordFeedback, setPasswordFeedback] = useState<Feedback>(null)
  const [sessionFeedback, setSessionFeedback] = useState<Feedback>(null)
  const [confirmEverywhere, setConfirmEverywhere] = useState(false)
  const [githubFeedback, setGithubFeedback] = useState<Feedback>(null)
  const [githubStep, setGithubStep] = useState<'connect' | 'disconnect' | null>(null)
  const [repositories, setRepositories] = useState<GitHubRepository[] | null>(null)
  const [busy, setBusy] = useState<Busy>(null)

  const loadSessions = useCallback((signal: AbortSignal) => fetchSessions(signal).catch(asResourceError), [])
  const { state: sessions, refresh } = useHistoryResource('account-sessions', loadSessions)
  const loadEmail = useCallback((signal: AbortSignal) => fetchEmailStatus(signal).catch(asResourceError), [])
  const { state: emailStatus, refresh: refreshEmail } = useHistoryResource('account-email', loadEmail)
  const loadGitHub = useCallback((signal: AbortSignal) => fetchGitHubConnection(signal).catch(asResourceError), [])
  const { state: github, refresh: refreshGitHub } = useHistoryResource('account-github', loadGitHub)

  // The OAuth callback returns here with a fixed outcome word; show it once, then clean the URL.
  const outcome = search.get('github')
  useEffect(() => {
    if (!outcome) return
    setGithubFeedback(connectionOutcomes[outcome] ?? connectionOutcomes.failed)
    navigate({ pathname: '/account', hash: '#github' }, { replace: true })
  }, [outcome, navigate])

  if (!user) return null

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy('profile'); setProfileFeedback(null)
    try { setUser(await updateProfile(name.trim())); setProfileFeedback({ tone: 'success', text: 'Profile saved.' }) }
    catch (error) { setProfileFeedback({ tone: 'error', text: message(error, 'Profile could not be saved.') }) }
    finally { setBusy(null) }
  }

  async function requestEmailChange(password: string) {
    if (busy) return false
    setBusy('email'); setEmailFeedback(null)
    try {
      const result = await changeEmail(newEmail.trim(), password)
      setEmailFeedback({ tone: result.delivery === 'sent' ? 'success' : 'error', text: result.message })
      if (result.delivery === 'sent') { setEmailOpen(false); setNewEmail(''); refreshEmail() }
      return true
    } catch (error) { setEmailFeedback({ tone: 'error', text: message(error, 'The email change could not be requested.') }); return false }
    finally { setBusy(null) }
  }

  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const problem = passwordProblem(next, confirmation)
    if (problem) { setPasswordFeedback({ tone: 'error', text: problem }); return }
    setBusy('password'); setPasswordFeedback(null)
    try {
      setUser(await changePassword(current, next))
      setCurrent(''); setNext(''); setConfirmation('')
      setPasswordFeedback({ tone: 'success', text: 'Password changed. Other sessions were signed out.' })
      refresh()
    } catch (error) { setPasswordFeedback({ tone: 'error', text: message(error, 'Password could not be changed.') }) }
    finally { setBusy(null) }
  }

  async function signOutOthers() {
    if (busy) return
    setBusy('sessions'); setSessionFeedback(null)
    try { setSessionFeedback({ tone: 'success', text: await revokeOtherSessions() }); refresh() }
    catch (error) { setSessionFeedback({ tone: 'error', text: message(error, 'Sessions could not be updated.') }) }
    finally { setBusy(null) }
  }

  async function signOutSession(item: SessionInfo) {
    if (busy) return
    setBusy(`session:${item.id}`); setSessionFeedback(null)
    try {
      const text = await revokeSession(item.id)
      if (item.current) { refreshAuth(); return }
      setSessionFeedback({ tone: 'success', text }); refresh()
    } catch (error) { setSessionFeedback({ tone: 'error', text: message(error, 'The session could not be signed out.') }) }
    finally { setBusy(null) }
  }

  async function signOutEverywhere() {
    if (busy) return
    setBusy('sessions'); setSessionFeedback(null)
    try { await revokeAllSessions(); refreshAuth() }
    catch (error) { setSessionFeedback({ tone: 'error', text: message(error, 'Sessions could not be updated.') }); setBusy(null) }
  }

  async function connectGitHub(password: string) {
    if (busy) return false
    setBusy('github'); setGithubFeedback(null)
    try {
      const url = await startGitHubConnection(password)
      if (!isGitHubAuthorizationUrl(url)) throw new Error('The service returned an unexpected response.')
      window.location.assign(url)
      return true
    } catch (error) { setGithubFeedback({ tone: 'error', text: message(error, 'GitHub authorization could not be started.') }); setBusy(null); return false }
  }

  async function removeGitHub(password: string) {
    if (busy) return false
    setBusy('github'); setGithubFeedback(null)
    try {
      const result = await disconnectGitHub(password)
      setGithubFeedback({ tone: 'success', text: result.message }); setGithubStep(null); setRepositories(null); refreshGitHub()
      return true
    } catch (error) { setGithubFeedback({ tone: 'error', text: message(error, 'GitHub could not be disconnected.') }); return false }
    finally { setBusy(null) }
  }

  async function loadRepositories() {
    if (busy) return
    setBusy('github'); setGithubFeedback(null)
    try { setRepositories(await fetchGitHubRepositories()) }
    catch (error) { setGithubFeedback({ tone: 'error', text: message(error, 'Repositories could not be loaded.') }) }
    finally { setBusy(null) }
  }

  const email = emailStatus.status === 'ready' ? emailStatus.data : null
  const others = sessions.status === 'ready' ? sessions.data.filter(item => !item.current).length : 0

  return <section aria-labelledby="account-title">
    <PageHeader id="account-title" title="Account" description="Your profile, sign-in security, connected GitHub account and active sessions.">
      <button type="button" className="button-secondary" disabled={busy !== null}
        onClick={() => { setBusy('logout'); void logout() }}>Sign out</button>
    </PageHeader>
    <div className="account-grid">
      <section className="panel" aria-labelledby="profile-title">
        <h3 id="profile-title" className="aside-title">Profile</h3>
        <dl className="meta-list account-facts">
          <div><dt>Email</dt><dd className="account-email">{user.email}
            {email?.available && <span className={`status-tag${email.verified ? ' status-tag--success' : ' status-tag--warning'}`}>{email.verified ? 'Verified' : 'Unverified'}</span>}</dd></div>
          <div><dt>Role</dt><dd><span className={`status-tag${user.role === 'admin' ? ' status-tag--success' : ''}`}>{user.role === 'admin' ? 'Administrator' : 'Member'}</span></dd></div>
          <div><dt>Member since</dt><dd><ReviewTimestamp value={user.created_at} /></dd></div>
        </dl>
        {email?.pending_email && <p className="notice notice--info" role="status">
          Waiting for confirmation of <strong>{email.pending_email}</strong>. Your current address stays active until you confirm.</p>}
        <form className="auth-form" onSubmit={saveProfile}>
          <div className="auth-field"><label htmlFor="account-name">Display name</label>
            <input id="account-name" value={name} maxLength={100} required autoComplete="name" onChange={event => setName(event.target.value)} disabled={busy !== null} /></div>
          <FeedbackLine feedback={profileFeedback} />
          <div><button type="submit" className="button-secondary" disabled={busy !== null || !name.trim() || name.trim() === user.display_name}>
            {busy === 'profile' ? 'Saving…' : 'Save profile'}</button></div>
        </form>
        {email?.available && <div className="account-subsection">
          <FeedbackLine feedback={emailFeedback} />
          {!emailOpen ? <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => { setEmailOpen(true); setEmailFeedback(null) }}>
            Change email address</button> : <>
            <div className="auth-field"><label htmlFor="account-new-email">New email address</label>
              <input id="account-new-email" type="email" autoComplete="email" maxLength={254} value={newEmail}
                onChange={event => setNewEmail(event.target.value)} disabled={busy !== null} /></div>
            {newEmail.trim() && <ConfirmWithPassword id="account-email-password" busy={busy !== null} submitLabel={busy === 'email' ? 'Sending…' : 'Send confirmation link'}
              prompt="We’ll email a confirmation link to the new address. Confirming it signs out every session."
              onConfirm={requestEmailChange} onCancel={() => { setEmailOpen(false); setNewEmail('') }} />}
            {!newEmail.trim() && <button type="button" className="button-secondary" onClick={() => setEmailOpen(false)}>Cancel</button>}
          </>}
        </div>}
      </section>
      <section className="panel" aria-labelledby="password-title">
        <h3 id="password-title" className="aside-title">Change password</h3>
        <form className="auth-form" onSubmit={savePassword}>
          <PasswordField id="account-current" label="Current password" value={current} onChange={setCurrent} autoComplete="current-password" disabled={busy !== null} />
          <PasswordField id="account-new" label="New password" value={next} onChange={setNext} autoComplete="new-password"
            disabled={busy !== null} describedBy="account-new-hint" minLength={12} />
          <p className="input-help" id="account-new-hint">{PASSWORD_HINT}</p>
          <PasswordField id="account-confirm" label="Confirm new password" value={confirmation} onChange={setConfirmation}
            autoComplete="new-password" disabled={busy !== null} minLength={12} />
          <FeedbackLine feedback={passwordFeedback} />
          <div><button type="submit" className="button-primary" disabled={busy !== null || !current || !next || !confirmation}>
            {busy === 'password' ? 'Changing…' : 'Change password'}</button></div>
        </form>
      </section>
      <section className="panel account-wide" id="github" aria-labelledby="github-title">
        <h3 id="github-title" className="aside-title">GitHub</h3>
        <FeedbackLine feedback={githubFeedback} />
        {github.status === 'loading' && <p className="muted" role="status">Loading GitHub connection…</p>}
        {github.status === 'error' && <p className="pr-error" role="alert">{github.error.message}</p>}
        {github.status === 'ready' && (!github.data.available || !github.data.configured && !github.data.connected
          ? <p className="muted">{!github.data.available ? 'GitHub connections become available after the server’s database is upgraded.'
            : 'GitHub connections are not configured on this server. Public pull requests remain available.'}</p>
          : github.data.connected ? <>
            <dl className="meta-list account-facts">
              <div><dt>Connected account</dt><dd><a className="text-link" href={`https://github.com/${github.data.login}`} target="_blank" rel="noreferrer noopener">@{github.data.login}</a></dd></div>
              <div><dt>Connected</dt><dd>{github.data.connected_at ? <ReviewTimestamp value={github.data.connected_at} /> : '—'}</dd></div>
              <div><dt>Access</dt><dd>{github.data.scopes.length ? github.data.scopes.join(', ') : 'Set by the GitHub App installation'}</dd></div>
            </dl>
            {!github.data.configured&&<p className="notice notice--warning">GitHub access is paused because server credentials are unavailable. You can still disconnect locally; manual revocation on GitHub may be required.</p>}
            <p className="input-help">Pull requests you fetch use this account, so repositories it can read — including private ones — can be reviewed. The token stays on the server, encrypted.</p>
            {githubStep === 'disconnect'
              ? <ConfirmWithPassword id="github-disconnect-password" busy={busy !== null} danger submitLabel={busy === 'github' ? 'Disconnecting…' : 'Disconnect GitHub'}
                prompt="Disconnecting deletes the stored token and asks GitHub to revoke this app’s authorization."
                onConfirm={removeGitHub} onCancel={() => setGithubStep(null)} />
              : <div className="row-actions">
                <button type="button" className="button-secondary" disabled={busy !== null || !github.data.configured} onClick={() => void loadRepositories()}>
                  {busy === 'github' ? 'Loading…' : repositories ? 'Refresh repositories' : 'Show accessible repositories'}</button>
                <button type="button" className="button-secondary danger-action" disabled={busy !== null} onClick={() => setGithubStep('disconnect')}>Disconnect</button>
              </div>}
            {repositories && <p className="input-help">Up to 100 recently updated repositories are shown. GitHub App access is limited to repositories selected at installation.</p>}
            {repositories && (repositories.length === 0 ? <p className="muted">No repositories are accessible with this connection.</p>
              : <ul className="file-list repo-list" aria-label="Accessible repositories">{repositories.map(repo => <li key={repo.full_name}>
                <div className="pr-file-heading"><a className="text-link" href={repo.html_url} target="_blank" rel="noreferrer noopener">{repo.full_name}</a>
                  <span className={`status-tag${repo.private ? ' status-tag--warning' : ''}`}>{repo.private ? 'Private' : 'Public'}</span></div>
              </li>)}</ul>)}
          </> : githubStep === 'connect'
            ? <ConfirmWithPassword id="github-connect-password" busy={busy !== null} submitLabel={busy === 'github' ? 'Opening GitHub…' : 'Continue to GitHub'}
              prompt="You’ll be sent to GitHub to approve read access. Start and finish in this browser within 10 minutes."
              onConfirm={connectGitHub} onCancel={() => setGithubStep(null)} />
            : <>
              <p className="muted">Connect your GitHub account to review pull requests from repositories it can access, including private ones.</p>
              <div><button type="button" className="button-primary" disabled={busy !== null} onClick={() => { setGithubStep('connect'); setGithubFeedback(null) }}>Connect GitHub</button></div>
            </>)}
      </section>
      <section className="panel account-wide" aria-labelledby="sessions-title">
        <div className="section-heading"><h3 id="sessions-title" className="aside-title">Active sessions</h3>
          <div className="row-actions section-actions">
            <button type="button" className="button-secondary" disabled={busy !== null || others === 0} onClick={() => void signOutOthers()}>Sign out other sessions</button>
            <button type="button" className="button-secondary danger-action" disabled={busy !== null || sessions.status !== 'ready'}
              onClick={() => setConfirmEverywhere(true)}>Sign out everywhere</button>
          </div></div>
        <p className="input-help">Sessions end after 8 hours of inactivity and always within 7 days. Browser labels are approximate; older sessions may have no device details.</p>
        {confirmEverywhere && <div className="row-confirm" role="group" aria-label="Confirm signing out everywhere">
          <p>Sign out of every session, including this one?</p>
          <button type="button" className="button-primary danger-button" disabled={busy !== null} onClick={() => void signOutEverywhere()}>Sign out everywhere</button>
          <button type="button" className="button-secondary" onClick={() => setConfirmEverywhere(false)}>Cancel</button>
        </div>}
        <FeedbackLine feedback={sessionFeedback} />
        {sessions.status === 'loading' && <p className="muted" role="status">Loading sessions…</p>}
        {sessions.status === 'error' && <p className="pr-error" role="alert">{sessions.error.message}</p>}
        {sessions.status === 'ready' && <ul className="file-list session-list">{sessions.data.map(item => <li key={item.id}>
          <div className="pr-file-heading">
            <span className="session-name">{sessionName(item)}{item.current && <span className="status-tag status-tag--success">This device</span>}</span>
            <button type="button" className="button-secondary button-small" disabled={busy !== null}
              aria-label={item.current ? 'Sign out this device' : `Sign out ${sessionName(item)}`} onClick={() => void signOutSession(item)}>
              {busy === `session:${item.id}` ? 'Signing out…' : 'Sign out'}</button>
          </div>
          <p className="muted session-meta">Signed in <ReviewTimestamp value={item.created_at} /> · Last active <ReviewTimestamp value={item.last_seen_at} /></p>
        </li>)}</ul>}
      </section>
    </div>
  </section>
}
