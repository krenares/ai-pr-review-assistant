import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import { asResourceError, changePassword, fetchSessions, revokeOtherSessions, updateProfile } from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import { PASSWORD_HINT, PasswordField, passwordProblem } from '../components/AuthLayout'
import PageHeader from '../components/PageHeader'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

type Feedback = { tone: 'success' | 'error'; text: string } | null

function FeedbackLine({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  return feedback.tone === 'error' ? <p className="pr-error" role="alert">{feedback.text}</p>
    : <p className="notice notice--info" role="status">{feedback.text}</p>
}

export default function AccountPage() {
  const { user, setUser, logout } = useAuth()
  const [name, setName] = useState(user?.display_name ?? '')
  const [profileFeedback, setProfileFeedback] = useState<Feedback>(null)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [passwordFeedback, setPasswordFeedback] = useState<Feedback>(null)
  const [sessionFeedback, setSessionFeedback] = useState<Feedback>(null)
  const [busy, setBusy] = useState<'profile' | 'password' | 'sessions' | 'logout' | null>(null)
  const load = useCallback((signal: AbortSignal) => fetchSessions(signal).catch(asResourceError), [])
  const { state: sessions, refresh } = useHistoryResource('account-sessions', load)
  if (!user) return null

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy('profile'); setProfileFeedback(null)
    try { setUser(await updateProfile(name.trim())); setProfileFeedback({ tone: 'success', text: 'Profile saved.' }) }
    catch (error) { setProfileFeedback({ tone: 'error', text: error instanceof Error ? error.message : 'Profile could not be saved.' }) }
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
    } catch (error) { setPasswordFeedback({ tone: 'error', text: error instanceof Error ? error.message : 'Password could not be changed.' }) }
    finally { setBusy(null) }
  }

  async function signOutOthers() {
    if (busy) return
    setBusy('sessions'); setSessionFeedback(null)
    try { setSessionFeedback({ tone: 'success', text: await revokeOtherSessions() }); refresh() }
    catch (error) { setSessionFeedback({ tone: 'error', text: error instanceof Error ? error.message : 'Sessions could not be updated.' }) }
    finally { setBusy(null) }
  }

  return <section aria-labelledby="account-title">
    <PageHeader id="account-title" title="Account" description="Your profile, password and active sessions.">
      <button type="button" className="button-secondary" disabled={busy !== null}
        onClick={() => { setBusy('logout'); void logout() }}>Sign out</button>
    </PageHeader>
    <div className="account-grid">
      <section className="panel" aria-labelledby="profile-title">
        <h3 id="profile-title" className="aside-title">Profile</h3>
        <dl className="meta-list account-facts">
          <div><dt>Email</dt><dd>{user.email}</dd></div>
          <div><dt>Role</dt><dd><span className={`status-tag${user.role === 'admin' ? ' status-tag--success' : ''}`}>{user.role === 'admin' ? 'Administrator' : 'Member'}</span></dd></div>
          <div><dt>Member since</dt><dd><ReviewTimestamp value={user.created_at} /></dd></div>
        </dl>
        <form className="auth-form" onSubmit={saveProfile}>
          <div className="auth-field"><label htmlFor="account-name">Display name</label>
            <input id="account-name" value={name} maxLength={100} required autoComplete="name" onChange={event => setName(event.target.value)} disabled={busy !== null} /></div>
          <FeedbackLine feedback={profileFeedback} />
          <div><button type="submit" className="button-secondary" disabled={busy !== null || !name.trim() || name.trim() === user.display_name}>
            {busy === 'profile' ? 'Saving…' : 'Save profile'}</button></div>
        </form>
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
      <section className="panel account-sessions" aria-labelledby="sessions-title">
        <div className="section-heading"><h3 id="sessions-title" className="aside-title">Active sessions</h3>
          <button type="button" className="button-secondary" disabled={busy !== null || sessions.status !== 'ready' || sessions.data.length < 2}
            onClick={() => void signOutOthers()}>Sign out other sessions</button></div>
        <p className="input-help">Sessions end after 8 hours of inactivity and always within 7 days.</p>
        <FeedbackLine feedback={sessionFeedback} />
        {sessions.status === 'loading' && <p className="muted" role="status">Loading sessions…</p>}
        {sessions.status === 'error' && <p className="pr-error" role="alert">{sessions.error.message}</p>}
        {sessions.status === 'ready' && <ul className="file-list">{sessions.data.map(item => <li key={item.id}>
          <div className="pr-file-heading"><span>Signed in <ReviewTimestamp value={item.created_at} /></span>
            {item.current ? <span className="status-tag status-tag--success">This device</span> : <span className="muted">Last active <ReviewTimestamp value={item.last_seen_at} /></span>}</div>
        </li>)}</ul>}
      </section>
    </div>
  </section>
}
