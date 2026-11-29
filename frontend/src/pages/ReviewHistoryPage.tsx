import ModelIdentity from '../components/ModelIdentity'
import { useCallback } from 'react'
import { Link, useSearchParams } from 'react-router'
import { fetchReviewHistory } from '../api/reviewHistory'
import EmptyState from '../components/EmptyState'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'
import { useAuth } from '../auth/AuthContext'
import PageHeader from '../components/PageHeader'

const providerLabel = (provider: string) => provider === 'Gemini' ? 'Google Gemini' : provider === 'Anthropic' || provider === 'Claude' ? 'Claude (Anthropic)' : provider

export default function ReviewHistoryPage() {
  const { isAdmin } = useAuth()
  const [search, setSearch] = useSearchParams()
  const parsed = Number(search.get('offset') || '0')
  const offset = Number.isSafeInteger(parsed) && parsed >= 0 && parsed <= 100000 ? parsed : 0
  const load = useCallback((signal: AbortSignal) => fetchReviewHistory(offset, signal), [offset])
  const { state, refresh } = useHistoryResource(`history:${offset}`, load)
  return <section className="review-history" aria-labelledby="history-title">
    <PageHeader id="history-title" title="Review History" description="Open a saved AI review to see its findings and recommendations.">
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
    </PageHeader>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved reviews…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>Could not load review history</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      {state.data.items.length === 0 ? (offset === 0
        ? <EmptyState icon="history" title="No saved reviews yet"
          description={isAdmin ? 'Your completed AI reviews will appear here.' : 'Reviews saved to your account will appear here.'}
          actionLabel={isAdmin ? 'Explore a pull request' : undefined} actionTo={isAdmin ? '/reviews/new' : undefined} />
        : <div className="panel"><h3>No reviews on this page</h3><p>The available history may have changed.</p>
          <Link className="text-link" to="/reviews/history">Return to the first page</Link></div>)
        : <><p className="list-summary" role="status">Showing {offset + 1}–{offset + state.data.items.length} of {state.data.total} saved reviews · newest first</p>
          <ol className="list-panel">{state.data.items.map(review => <li className="list-row" key={review.id}>
            <div className="list-row-heading"><h3 className="list-row-title"><Link to={`/reviews/history/${review.id}?offset=${offset}`}>
              {review.repository_owner}/{review.repository_name} <span>#{review.pr_number}</span></Link></h3>
              <div className="list-row-tags">{review.is_partial && <span className="status-tag status-tag--warning">Partial</span>}
                <span className={`status-tag review-status${review.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{review.status}</span></div></div>
            <p className="list-row-summary">{review.summary || 'No summary saved.'}</p>
            <div className="list-row-meta"><span className="provider-chip">{providerLabel(review.provider)}</span>
              <ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} />
              <span className={`count-pill${review.finding_count ? '' : ' is-zero'}`}>{review.finding_count} {review.finding_count === 1 ? 'finding' : 'findings'}</span>
              <ReviewTimestamp value={review.created_at} /></div>
          </li>)}</ol></>}
      {(state.data.total > state.data.limit || offset > 0) && <nav className="history-pagination" aria-label="Review history pagination">
        <button className="button-secondary" disabled={offset === 0} onClick={() => setSearch({ offset: String(Math.max(0, offset - state.data.limit)) })}>Previous</button>
        <span className="muted">Page {Math.floor(offset / state.data.limit) + 1} of {Math.max(1, Math.ceil(state.data.total / state.data.limit))}</span>
        <button className="button-secondary" disabled={offset + state.data.limit >= state.data.total || offset + state.data.limit > 100000}
          onClick={() => setSearch({ offset: String(offset + state.data.limit) })}>Next</button>
      </nav>}
    </>}
  </section>
}
