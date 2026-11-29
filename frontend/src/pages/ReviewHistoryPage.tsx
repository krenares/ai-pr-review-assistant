import ModelIdentity from '../components/ModelIdentity'
import { useCallback } from 'react'
import { Link, useSearchParams } from 'react-router'
import { fetchReviewHistory } from '../api/reviewHistory'
import EmptyState from '../components/EmptyState'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'
import PageHeader from '../components/PageHeader'

const providerLabel = (provider: string) => provider === 'Gemini' ? 'Google Gemini' : provider === 'Anthropic' || provider === 'Claude' ? 'Claude (Anthropic)' : provider

export default function ReviewHistoryPage() {
  const [search, setSearch] = useSearchParams()
  const parsed = Number(search.get('offset') || '0')
  const offset = Number.isSafeInteger(parsed) && parsed >= 0 && parsed <= 100000 ? parsed : 0
  const load = useCallback((signal: AbortSignal) => fetchReviewHistory(offset, signal), [offset])
  const { state, refresh } = useHistoryResource(`history:${offset}`, load)
  return <section className="review-history" aria-labelledby="history-title">
    <PageHeader id="history-title" title="Review History" description="Saved AI reviews, newest first. Open one to see findings and recommendations.">
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
    </PageHeader>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved reviews…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>Could not load review history</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      {state.data.items.length === 0 ? (offset === 0
        ? <EmptyState icon="history" title="No saved reviews yet"
          description="Your completed AI reviews will appear here."
          actionLabel="Explore a pull request" actionTo="/reviews/new" />
        : <div className="panel"><h3>No reviews on this page</h3><p>The available history may have changed.</p>
          <Link className="text-link" to="/reviews/history">Return to the first page</Link></div>)
        : <><p className="list-summary" role="status">Showing {offset + 1}–{offset + state.data.items.length} of {state.data.total} saved reviews · newest first</p>
          <ol className="history-list">{state.data.items.map(review => <li className="panel history-card" key={review.id}>
            <div className="history-card-heading"><h3><Link to={`/reviews/history/${review.id}?offset=${offset}`}>
              {review.repository_owner}/{review.repository_name} <span>#{review.pr_number}</span></Link></h3>
              <div className="card-heading-actions">{review.is_partial && <span className="status-tag status-tag--warning">Partial</span>}
                <span className={`status-tag review-status${review.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{review.status}</span></div></div>
            <p className="history-summary">{review.summary || 'No summary saved.'}</p>
            <dl className="history-meta"><div><dt>Provider / model</dt><dd><span className="provider-chip">{providerLabel(review.provider)}</span> <ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} /></dd></div>
              <div><dt>Findings</dt><dd><span className={`count-pill${review.finding_count ? '' : ' is-zero'}`}>{review.finding_count}</span></dd></div>
              <div><dt>Saved</dt><dd><ReviewTimestamp value={review.created_at} /></dd></div></dl>
          </li>)}</ol></>}
      {(state.data.total > 0 || offset > 0) && <nav className="history-pagination" aria-label="Review history pagination">
        <button className="button-secondary" disabled={offset === 0} onClick={() => setSearch({ offset: String(Math.max(0, offset - state.data.limit)) })}>Previous</button>
        <span className="muted">Page {Math.floor(offset / state.data.limit) + 1} of {Math.max(1, Math.ceil(state.data.total / state.data.limit))}</span>
        <button className="button-secondary" disabled={offset + state.data.limit >= state.data.total || offset + state.data.limit > 100000}
          onClick={() => setSearch({ offset: String(offset + state.data.limit) })}>Next</button>
      </nav>}
    </>}
  </section>
}
