import ModelIdentity from '../components/ModelIdentity'
import { useCallback } from 'react'
import { Link, useSearchParams } from 'react-router'
import { fetchReviewHistory } from '../api/reviewHistory'
import EmptyState from '../components/EmptyState'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

export default function ReviewHistoryPage() {
  const [search, setSearch] = useSearchParams()
  const parsed = Number(search.get('offset') || '0')
  const offset = Number.isSafeInteger(parsed) && parsed >= 0 && parsed <= 100000 ? parsed : 0
  const load = useCallback((signal: AbortSignal) => fetchReviewHistory(offset, signal), [offset])
  const { state, refresh } = useHistoryResource(`history:${offset}`, load)
  return <section className="review-history" aria-labelledby="history-title">
    <div className="history-toolbar">
      <div className="page-introduction"><p className="eyebrow">SAVED REVIEWS</p>
        <h2 id="history-title">Review History</h2><p>Revisit saved recommendations. Reading history never starts a new AI analysis.</p></div>
      <div className="history-actions"><button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
        <Link className="button-primary" to="/reviews/new">New review</Link></div>
    </div>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved reviews…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>Could not load review history</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      {state.data.items.length === 0 ? (offset === 0
        ? <EmptyState icon="history" title="No saved reviews yet"
          description="Completed AI analyses are saved here. Fetching a pull request alone does not create a review."
          actionLabel="Explore a pull request" actionTo="/reviews/new" />
        : <div className="panel"><h3>No reviews on this page</h3><p>The available history may have changed.</p>
          <Link className="text-link" to="/reviews/history">Return to the first page</Link></div>)
        : <><p className="input-help" role="status">Showing {offset + 1}–{offset + state.data.items.length} of {state.data.total} saved reviews · newest first</p>
          <ol className="history-list">{state.data.items.map(review => <li className="panel history-card" key={review.id}>
            <div className="history-card-heading"><h3><Link to={`/reviews/history/${review.id}?offset=${offset}`}>
              {review.repository_owner}/{review.repository_name} <span>#{review.pr_number}</span></Link></h3>
              <span className={`status-tag review-status${review.status === 'completed' ? ' available' : ''}`}>{review.status}</span></div>
            <p className="history-summary">{review.summary || 'No summary saved.'}</p>
            <dl className="history-meta"><div><dt>Provider / model</dt><dd>{review.provider === 'Gemini' ? 'Google Gemini' : review.provider} · <ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} /></dd></div>
              <div><dt>Findings</dt><dd>{review.finding_count}</dd></div>
              <div><dt>Saved</dt><dd><ReviewTimestamp value={review.created_at} /></dd></div></dl>
            {review.is_partial && <p className="input-help">Partial PR analysis</p>}
          </li>)}</ol></>}
      {(state.data.total > 0 || offset > 0) && <nav className="history-pagination" aria-label="Review history pagination">
        <button className="button-secondary" disabled={offset === 0} onClick={() => setSearch({ offset: String(Math.max(0, offset - state.data.limit)) })}>Previous</button>
        <span className="input-help">{state.data.total.toLocaleString()} saved reviews</span>
        <button className="button-secondary" disabled={offset + state.data.limit >= state.data.total || offset + state.data.limit > 100000}
          onClick={() => setSearch({ offset: String(offset + state.data.limit) })}>Next</button>
      </nav>}
    </>}
  </section>
}
