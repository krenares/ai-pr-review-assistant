import { DeveloperWorkspace } from '../components/DeveloperAllowance'
import { useCallback } from 'react'
import { Link } from 'react-router'
import Icon from '../components/Icon'
import ModelIdentity from '../components/ModelIdentity'
import ReviewTimestamp from '../components/ReviewTimestamp'
import { fetchDashboard } from '../api/dashboard'
import type { DashboardSummary } from '../api/dashboard'
import type { HistoryRequestError } from '../api/reviewHistory'
import useHistoryResource from '../hooks/useHistoryResource'
import { useAuth } from '../auth/AuthContext'
import PageHeader from '../components/PageHeader'

const providerNames = { OpenAI: 'OpenAI', Anthropic: 'Claude (Anthropic)', Gemini: 'Google Gemini' }
type DashboardState = { status: 'loading' } | { status: 'error'; error: HistoryRequestError }
  | { status: 'ready'; data: DashboardSummary }

export function DashboardOverview({ state, onRetry }: { state: DashboardState; onRetry: () => void }) {
  const { isAdmin } = useAuth()
  if (state.status === 'loading') return <section className="panel dashboard-state" role="status">
    <h2>Loading saved review activity…</h2><p>Reading your saved review totals and recent activity.</p>
  </section>
  if (state.status === 'error') return <section className="panel dashboard-state pr-error" role="alert">
    <h2>Saved review data is unavailable</h2><p>{state.error.message}</p>
    <p>Counts cannot be displayed until saved data is available.</p>
    <button className="button-secondary" type="button" onClick={onRetry}>Try again</button>
  </section>
  const data = state.data
  const represented = data.reviews_by_provider.filter(item => item.saved_reviews > 0).length
  const largest = Math.max(1, ...data.reviews_by_provider.map(item => item.saved_reviews))
  return <>
    <section className="metric-grid dashboard-metrics" aria-label="Saved AI review metrics">
      <article className="panel metric-card"><div className="metric-heading"><h2>Total saved reviews</h2><span className="metric-icon"><Icon name="history" /></span></div>
        <p className="metric-value">{data.total_saved_reviews.toLocaleString()}</p><p className="muted small-text">One provider/model run per review.</p></article>
      <article className="panel metric-card"><div className="metric-heading"><h2>Saved AI findings</h2><span className="metric-icon"><Icon name="review" /></span></div>
        <p className="metric-value">{data.total_saved_ai_findings.toLocaleString()}</p><p className="muted small-text">Reported findings, not unique defects.</p></article>
      <article className="panel metric-card"><div className="metric-heading"><h2>Providers represented</h2><span className="metric-icon"><Icon name="comparison" /></span></div>
        <p className="metric-value">{represented} <span className="muted small-text">/ {data.reviews_by_provider.length}</span></p>
        <p className="muted small-text">Providers with saved reviews.</p></article>
    </section>
    <p className="input-help dashboard-scope">AI review activity only. Static-analysis findings are tracked separately in Scan History.</p>
    <div className="dashboard-columns">
      <section className="panel dashboard-recent-panel" aria-labelledby="dashboard-recent-title">
        <div className="panel-heading"><h2 id="dashboard-recent-title">Recent reviews</h2><Link className="text-link" to="/reviews/history">View all →</Link></div>
        {data.recent_reviews.length === 0 ? <div className="dashboard-empty">
          <Icon name="history" /><h3>No saved reviews yet</h3>
          {isAdmin ? <><p>Start with a pull request to create your first saved review.</p>
            <Link className="button-secondary" to="/reviews/new">Start a new review</Link></> : <p>Reviews saved to your account will appear here.</p>}
        </div> : <ol className="dashboard-recent-list">{data.recent_reviews.map(review => <li key={review.id}>
          <div className="dashboard-recent-heading"><h3><Link to={`/reviews/history/${review.id}`}>
            {review.repository_owner}/{review.repository_name} <span>#{review.pr_number}</span></Link></h3>
            <span className={`status-tag review-status${review.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{review.status}</span></div>
          <p className="dashboard-review-summary">{review.summary || 'No summary saved.'}</p>
          <div className="dashboard-recent-meta"><span className="provider-chip">{providerNames[review.provider === 'Claude' ? 'Anthropic' : review.provider]}</span>
            <ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} />
            <span>{review.finding_count.toLocaleString()} {review.finding_count === 1 ? 'finding' : 'findings'}{review.is_partial ? ' · Partial coverage' : ''}</span>
            <span className="meta-end"><ReviewTimestamp value={review.created_at} /></span></div>
        </li>)}</ol>}
      </section>
      <div className="dashboard-side">
        <section className="panel dashboard-provider-panel" aria-labelledby="dashboard-provider-title">
          <div className="panel-heading"><h2 id="dashboard-provider-title">Reviews by provider</h2><span>All statuses</span></div>
          <dl className="dashboard-provider-counts">{data.reviews_by_provider.map(item => <div key={item.provider}>
            <dt>{providerNames[item.provider]}</dt><dd>{item.saved_reviews.toLocaleString()} <span className="muted small-text">saved {item.saved_reviews === 1 ? 'review' : 'reviews'}</span></dd>
            <span className="provider-bar" aria-hidden="true"><span style={{ width: `${(item.saved_reviews / largest) * 100}%` }} /></span>
          </div>)}</dl>
        </section>
      </div>
    </div>
  </>
}

const workflows = [
  { to: '/reviews/new', title: 'New Review', icon: 'review', text: 'Inspect a pull request and run an AI review.', adminOnly: true },
  { to: '/comparison', title: 'AI Comparison', icon: 'comparison', text: 'Compare saved findings across providers.' },
  { to: '/static-analysis', title: 'Static Analysis', icon: 'code', text: 'Run Semgrep rules on head and baseline.' },
  { to: '/quality-assessment', title: 'Combined Assessment', icon: 'layers', text: 'See AI and static findings side by side.' },
] as const

export default function DashboardPage() {
  const { isAdmin } = useAuth()
  const load = useCallback((signal: AbortSignal) => fetchDashboard(signal), [])
  const { state, refresh } = useHistoryResource('dashboard', load)
  return <>
    <PageHeader id="dashboard-title" title={isAdmin ? 'My Dashboard' : 'Dashboard'}
      description={isAdmin ? 'Your personal review workspace. Only reviews and scans you own appear here.' : undefined}>
      <button type="button" className="button-secondary" disabled={state.status === 'loading'} onClick={refresh}>Refresh saved data</button>
    </PageHeader>
    <DeveloperWorkspace />
    <div aria-busy={state.status === 'loading'}><DashboardOverview state={state} onRetry={refresh} /></div>
    <section className="dashboard-capabilities" aria-labelledby="dashboard-capabilities-title">
      <h2 id="dashboard-capabilities-title" className="section-title">Workflows</h2>
      <div className="dashboard-workflow-grid">
        {workflows.filter(item => isAdmin || !('adminOnly' in item)).map(item => !isAdmin && item.to === '/static-analysis'
          ? { ...item, to: '/static-analysis/history', title: 'Scan History', text: 'Revisit your saved Semgrep scans.' } : item).map(item => <Link className="panel workflow-card" to={item.to} key={item.to}>
          <span className="metric-icon"><Icon name={item.icon} /></span>
          <span><strong>{item.title}</strong><span className="muted">{item.text}</span></span>
        </Link>)}
      </div>
    </section>
  </>
}
