import { useCallback } from 'react'
import { Link } from 'react-router'
import Icon from '../components/Icon'
import ModelIdentity from '../components/ModelIdentity'
import ReviewTimestamp from '../components/ReviewTimestamp'
import { fetchDashboard } from '../api/dashboard'
import type { DashboardSummary } from '../api/dashboard'
import type { HistoryRequestError } from '../api/reviewHistory'
import useHistoryResource from '../hooks/useHistoryResource'

const providerNames = { OpenAI: 'OpenAI', Anthropic: 'Claude (Anthropic)', Gemini: 'Google Gemini' }
type DashboardState = { status: 'loading' } | { status: 'error'; error: HistoryRequestError }
  | { status: 'ready'; data: DashboardSummary }

export function DashboardOverview({ state, onRetry }: { state: DashboardState; onRetry: () => void }) {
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
  return <>
    <section className="metric-grid dashboard-metrics" aria-label="Saved AI review metrics">
      <article className="panel metric-card"><div className="metric-heading"><h2>Total saved reviews</h2><Icon name="history" /></div>
        <p className="metric-value">{data.total_saved_reviews.toLocaleString()}</p><p className="muted small-text">One saved provider/model run per review.</p></article>
      <article className="panel metric-card"><div className="metric-heading"><h2>Saved AI findings</h2><Icon name="review" /></div>
        <p className="metric-value">{data.total_saved_ai_findings.toLocaleString()}</p><p className="muted small-text">Reported findings, not unique defects.</p></article>
      <article className="panel metric-card"><div className="metric-heading"><h2>Providers represented</h2><Icon name="comparison" /></div>
        <p className="metric-value">{represented} <span className="muted small-text">/ {data.reviews_by_provider.length}</span></p>
        <p className="muted small-text">Providers with saved review activity.</p></article>
    </section>
    <p className="input-help dashboard-scope">AI review activity only. Static-analysis findings and benchmark results are separate.</p>
    <section className="panel dashboard-provider-panel" aria-labelledby="dashboard-provider-title">
      <div className="panel-heading"><h2 id="dashboard-provider-title">Reviews by provider</h2><span>All saved review statuses</span></div>
      <dl className="dashboard-provider-counts">{data.reviews_by_provider.map(item => <div key={item.provider}>
        <dt>{providerNames[item.provider]}</dt><dd>{item.saved_reviews.toLocaleString()} <span className="muted small-text">saved {item.saved_reviews === 1 ? 'review' : 'reviews'}</span></dd>
      </div>)}</dl>
    </section>
    <section className="panel dashboard-recent-panel" aria-labelledby="dashboard-recent-title">
      <div className="panel-heading"><h2 id="dashboard-recent-title">Recent reviews</h2><Link className="text-link" to="/reviews/history">View all saved reviews →</Link></div>
      {data.recent_reviews.length === 0 ? <div className="dashboard-empty">
        <Icon name="history" /><h3>No saved reviews yet</h3>
        <p>Start with a pull request to create your first saved review.</p>
        <Link className="button-secondary" to="/reviews/new">Start a new review</Link>
      </div> : <><p className="input-help">Latest {data.recent_reviews.length} saved {data.recent_reviews.length === 1 ? 'review' : 'reviews'} · newest first</p>
        <ol className="dashboard-recent-list">{data.recent_reviews.map(review => <li key={review.id}>
          <div className="dashboard-recent-heading"><h3><Link className="text-link" to={`/reviews/history/${review.id}`}>
            {review.repository_owner}/{review.repository_name} <span>#{review.pr_number}</span></Link></h3>
            <span className={`status-tag${review.status === 'completed' ? ' available' : ''}`}>{review.status}</span></div>
          <p className="dashboard-review-summary">{review.summary || 'No summary saved.'}</p>
          <p className="input-help">{providerNames[review.provider === 'Claude' ? 'Anthropic' : review.provider]} · <ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} /></p>
          <div className="dashboard-recent-meta"><span>{review.finding_count.toLocaleString()} {review.finding_count === 1 ? 'finding' : 'findings'}{review.is_partial ? ' · Partial coverage' : ''}</span>
            <ReviewTimestamp value={review.created_at} /></div>
        </li>)}</ol></>}
    </section>
  </>
}

export default function DashboardPage() {
  const load = useCallback((signal: AbortSignal) => fetchDashboard(signal), [])
  const { state, refresh } = useHistoryResource('dashboard', load)
  return <>
    <section className="welcome-panel">
      <div><p className="eyebrow">Review workspace</p><h2>A clearer view of every change.</h2><p>Your saved reviews, findings and next steps in one place.</p></div>
      <Link to="/reviews/new" className="button-primary">Start a new review <span aria-hidden="true">↗</span></Link>
    </section>
    <div className="dashboard-activity-toolbar"><div><h2>Saved review activity</h2><p className="input-help">Saved AI reviews · updated on refresh.</p></div>
      <button type="button" className="button-secondary" disabled={state.status === 'loading'} onClick={refresh}>Refresh saved data</button></div>
    <div aria-busy={state.status === 'loading'}><DashboardOverview state={state} onRetry={refresh} /></div>
    <section className="panel dashboard-capabilities" aria-labelledby="dashboard-capabilities-title">
      <div className="panel-heading"><h2 id="dashboard-capabilities-title">Explore your workspace</h2><span>Available workflows</span></div>
      <div className="dashboard-workflow-grid">
        <div><h3><Link className="text-link" to="/reviews/new">PR Explorer & AI reviews →</Link></h3><p>Inspect changes and choose a model.</p></div>
        <div><h3><Link className="text-link" to="/comparison">AI Comparison →</Link></h3><p>Compare saved findings across providers.</p></div>
        <div><h3><Link className="text-link" to="/static-analysis">Static Analysis →</Link></h3><p>Inspect rule findings and scan coverage.</p></div>
        <div><h3><Link className="text-link" to="/quality-assessment">Quality Assessment →</Link></h3><p>See AI and static evidence together.</p></div>
      </div>
    </section>
  </>
}
