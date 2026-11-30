import { PolicyEditor } from './DeveloperAllowance'
import { useCallback, useState } from 'react'
import { asResourceError, changeAccountRole, changeAccountStatus, fetchAccounts, issuePasswordReset } from '../api/auth'
import type { AccountAction, AdminAccount, IssuedReset, Role } from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import ReviewTimestamp from './ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

type Filter = 'pending' | 'active' | 'all'
type Pending = { id: string; kind: AccountAction | 'role' | 'reset'; role?: Role } | null
const statusTone = { pending: 'status-tag--warning', active: 'status-tag--success', deactivated: '', rejected: 'status-tag--danger' }
const confirmText: Record<string, string> = {
  reject: 'Reject this request? The person will not be able to sign in.',
  deactivate: 'Deactivate this account? All of its sessions end immediately. Saved data is kept.',
  role: 'Change this account’s role? Its sessions end so the new access applies on next sign-in.',
  reset: 'Send a single-use reset link? It is emailed when email delivery works, otherwise shown here once. Any earlier unused link stops working.',
}

/** Account administration only: no review, scan or finding content is requested or shown. */
export default function AccountManager({ initialFilter = 'pending', onChanged, title }: {
  initialFilter?: Filter; onChanged?: () => void; title?: string
}) {
  const { user } = useAuth()
  const load = useCallback((signal: AbortSignal) => fetchAccounts(signal).catch(asResourceError), [])
  const { state, refresh } = useHistoryResource('admin-users', load)
  const [filter, setFilter] = useState<Filter>(initialFilter)
  const [confirming, setConfirming] = useState<Pending>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(null)
  const [reset, setReset] = useState<{ account: AdminAccount; issued: IssuedReset } | null>(null)
  const [copied, setCopied] = useState(false)

  const accounts = state.status === 'ready' ? state.data : []
  const counts = { pending: accounts.filter(a => a.status === 'pending').length, active: accounts.filter(a => a.status === 'active').length, all: accounts.length }
  const visible = accounts.filter(a => filter === 'all' || a.status === filter)

  async function run(account: AdminAccount, pending: NonNullable<Pending>) {
    setBusy(account.id); setFeedback(null); setConfirming(null)
    try {
      if (pending.kind === 'reset') {
        const issued = await issuePasswordReset(account.id)
        if (issued.reset_token) { setReset({ account, issued }); setCopied(false) }
        else setFeedback({ tone: 'success', text: `A single-use reset link was emailed to ${account.email}. It expires in 30 minutes.` })
      } else {
        const updated = pending.kind === 'role' ? await changeAccountRole(account.id, pending.role!) : await changeAccountStatus(account.id, pending.kind)
        const outcome = pending.kind === 'role' ? (updated.role === 'admin' ? 'an administrator' : 'a member') : updated.status
        const note = updated.notification === 'sent' ? ' They were notified by email.'
          : updated.notification === 'failed' ? ' The notification email could not be sent.' : ''
        setFeedback({ tone: updated.notification === 'failed' ? 'error' : 'success', text: `${updated.display_name} is now ${outcome}.${note}` })
        refresh(); onChanged?.()
      }
    } catch (error) { setFeedback({ tone: 'error', text: error instanceof Error ? error.message : 'The change could not be saved.' }) }
    finally { setBusy(null) }
  }

  function request(account: AdminAccount, pending: NonNullable<Pending>) {
    if (pending.kind === 'approve' || pending.kind === 'reactivate') void run(account, pending)
    else setConfirming(pending)
  }

  const resetLink = reset ? `${typeof window !== 'undefined' && window.location ? window.location.origin : ''}/reset-password#token=${reset.issued.reset_token}` : ''
  async function copyLink() {
    try { await navigator.clipboard.writeText(resetLink); setCopied(true) } catch { setCopied(false) }
  }

  return <section className="account-manager" aria-label={title ?? 'Account management'}>
    {title && <div className="section-heading"><h3>{title}</h3>
      <button type="button" className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh list</button></div>}
    {reset && <section className="panel reset-panel" aria-labelledby="reset-title">
      <div className="section-heading"><h3 id="reset-title">Reset link for {reset.account.display_name}</h3>
        <button type="button" className="button-secondary" onClick={() => setReset(null)}>Done</button></div>
      <p className="input-help">{reset.issued.notification === 'failed' ? 'The reset email could not be sent, so the link is shown here instead. ' : ''}
        Shown once. Share it only with {reset.account.email}. It works one time and expires <ReviewTimestamp value={reset.issued.expires_at} />.</p>
      <div className="reset-link"><input aria-label="Single-use reset link" readOnly value={resetLink} onFocus={event => event.currentTarget.select()} />
        <button type="button" className="button-primary" onClick={() => void copyLink()}>{copied ? 'Copied' : 'Copy link'}</button></div>
    </section>}
    {feedback && <p className={feedback.tone === 'error' ? 'pr-error' : 'notice notice--info'} role={feedback.tone === 'error' ? 'alert' : 'status'}>{feedback.text}</p>}
    <div className="segmented" role="tablist" aria-label="Account filter">
      {(['pending', 'active', 'all'] as const).map(value => <button key={value} type="button" role="tab" aria-selected={filter === value}
        className={filter === value ? 'active' : undefined} onClick={() => setFilter(value)}>
        {value === 'pending' ? 'Pending' : value === 'active' ? 'Active' : 'All'} <span className="segmented-count">{counts[value]}</span></button>)}
    </div>
    {state.status === 'loading' && <div className="panel" role="status">Loading accounts…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>Accounts could not be loaded</h3><p className="muted">{state.error.message}</p>
      <button type="button" className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && (visible.length === 0
      ? <div className="panel empty-panel"><h3>{filter === 'pending' ? 'No pending requests' : 'No accounts'}</h3>
        <p className="muted">{filter === 'pending' ? 'New access requests will appear here for approval.' : 'Accounts matching this filter will appear here.'}</p></div>
      : <ul className="list-panel">{visible.map(account => {
        const self = account.id === user?.id
        const confirmingThis = confirming && confirming.id === account.id ? confirming : null
        return <li className="list-row account-row" key={account.id}>
          <div className="list-row-heading"><h3 className="list-row-title account-name">{account.display_name}{self && <span className="you-tag"> (you)</span>}</h3>
            <div className="list-row-tags">{account.role === 'admin' && <span className="provider-chip">Administrator</span>}
              {account.email_verified === false && <span className="status-tag status-tag--warning">Email unverified</span>}
              <span className={`status-tag review-status ${statusTone[account.status]}`}>{account.status}</span></div></div>
          <div className="list-row-meta"><span>{account.email}</span>
            <span>Requested <ReviewTimestamp value={account.created_at} /></span>
            <span>{account.last_login_at ? <>Last sign-in <ReviewTimestamp value={account.last_login_at} /></> : 'Never signed in'}</span></div>
          {account.role !== 'admin' && <PolicyEditor userId={account.id} />}
          {!self && !confirmingThis && <div className="row-actions">
            {account.status === 'pending' && <><button type="button" className="button-primary" disabled={busy !== null || account.email_verified === false}
              title={account.email_verified === false ? 'The applicant must verify their email address first.' : undefined}
              onClick={() => request(account, { id: account.id, kind: 'approve' })}>Approve</button>
              <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'reject' })}>Reject</button></>}
            {account.status === 'rejected' && <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'approve' })}>Approve</button>}
            {account.status === 'deactivated' && <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'reactivate' })}>Reactivate</button>}
            {account.status === 'active' && <>
              <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'reset' })}>Issue reset link</button>
              <button type="button" className="button-secondary" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'role', role: account.role === 'admin' ? 'user' : 'admin' })}>
                {account.role === 'admin' ? 'Make member' : 'Make administrator'}</button>
              <button type="button" className="button-secondary danger-action" disabled={busy !== null} onClick={() => request(account, { id: account.id, kind: 'deactivate' })}>Deactivate</button></>}
          </div>}
          {confirmingThis && <div className="row-confirm" role="group" aria-label="Confirm account change">
            <p>{confirmText[confirmingThis.kind]}</p>
            <button type="button" className={confirmingThis.kind === 'deactivate' || confirmingThis.kind === 'reject' ? 'button-primary danger-button' : 'button-primary'}
              disabled={busy !== null} onClick={() => void run(account, confirmingThis)}>Confirm</button>
            <button type="button" className="button-secondary" onClick={() => setConfirming(null)}>Cancel</button>
          </div>}
        </li>
      })}</ul>)}
  </section>
}
