import { useCallback } from 'react'
import { Link } from 'react-router'
import { asResourceError, fetchAdminSummary } from '../api/auth'
import type { AdminSummary } from '../api/auth'
import AccountManager from '../components/AccountManager'
import Icon from '../components/Icon'
import type { IconName } from '../components/Icon'
import PageHeader from '../components/PageHeader'
import useHistoryResource from '../hooks/useHistoryResource'

function StatCard({ label, value, detail, icon, tone }: { label: string; value: number; detail: string; icon: IconName; tone?: 'attention' }) {
  return <article className={`panel metric-card admin-stat${tone ? ` admin-stat--${tone}` : ''}`}>
    <div className="metric-heading"><h2>{label}</h2><span className="metric-icon"><Icon name={icon} /></span></div>
    <p className="metric-value">{value.toLocaleString()}</p>
    <p className="muted small-text">{detail}</p>
  </article>
}

/** Live account counts from the server; every number comes from the database. */
export function AdminOverview({ summary }: { summary: AdminSummary }) {
  return <section className="admin-stats" aria-label="Account overview">
    <StatCard label="Total accounts" value={summary.total} icon="users" detail={`${summary.active_admins} active ${summary.active_admins === 1 ? 'administrator' : 'administrators'}`} />
    <StatCard label="Active users" value={summary.active} icon="check" detail={`${summary.signed_in_last_7_days} signed in during the last 7 days`} />
    <StatCard label="Pending approval" value={summary.pending} icon="alert" tone={summary.pending > 0 ? 'attention' : undefined}
      detail={summary.pending > 0 ? 'Waiting for your decision' : 'No requests waiting'} />
    <StatCard label="Deactivated" value={summary.deactivated} icon="logout" detail={`${summary.rejected} rejected ${summary.rejected === 1 ? 'request' : 'requests'}`} />
  </section>
}

export default function AdminDashboardPage() {
  const load = useCallback((signal: AbortSignal) => fetchAdminSummary(signal).catch(asResourceError), [])
  const { state, refresh } = useHistoryResource('admin-summary', load)
  return <section aria-labelledby="admin-dashboard-title">
    <PageHeader id="admin-dashboard-title" title="Admin Dashboard" description="Accounts and access across the platform. Reviews and scans stay private to each account.">
      <button type="button" className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
      <Link className="button-secondary" to="/dashboard">My Dashboard</Link>
    </PageHeader>
    {state.status === 'loading' && <div className="panel dashboard-state" role="status">Loading account overview…</div>}
    {state.status === 'error' && <div className="panel dashboard-state pr-error" role="alert"><h2>Account overview is unavailable</h2>
      <p>{state.error.message}</p><button type="button" className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      <AdminOverview summary={state.data} />
      {state.data.pending > 0 && <p className="notice notice--warning admin-pending-notice" role="status">
        <strong>{state.data.pending} access {state.data.pending === 1 ? 'request is' : 'requests are'} waiting for approval.</strong> Review them below.</p>}
    </>}
    <div className="panel admin-manager">
      <AccountManager initialFilter="pending" onChanged={refresh} title="Access requests & accounts" />
    </div>
  </section>
}
