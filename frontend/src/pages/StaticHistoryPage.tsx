import { useCallback } from 'react'
import { Link, useSearchParams } from 'react-router'
import { fetchStaticHistory } from '../api/staticHistory'
import EmptyState from '../components/EmptyState'
import ReviewTimestamp from '../components/ReviewTimestamp'
import PageHeader from '../components/PageHeader'
import { useAuth } from '../auth/AuthContext'
import useHistoryResource from '../hooks/useHistoryResource'

export default function StaticHistoryPage() {
  const { isAdmin } = useAuth()
  const [search, setSearch] = useSearchParams()
  const rawOffset = search.get('offset') ?? '0'
  const parsed = Number(rawOffset)
  const offset = /^[0-9]+$/.test(rawOffset) && Number.isSafeInteger(parsed) ? parsed : -1
  const load = useCallback((signal: AbortSignal) => fetchStaticHistory(offset, signal), [offset])
  const { state, refresh } = useHistoryResource(`static-history:${offset}`, load)
  return <section aria-labelledby="static-history-title">
    <PageHeader id="static-history-title" title="Static Analysis History" back={{ to: '/static-analysis', label: 'Static Analysis' }}
      description="Saved Semgrep scans, revisions and findings.">
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
      {isAdmin && <Link className="button-primary" to="/static-analysis">New static scan</Link>}
    </PageHeader>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved static scans…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>Could not load scan history</h3><p>{state.error.message}</p>
      <button className="button-secondary" onClick={refresh}>Try again</button>{(offset < 0 || offset > 100000) && <p><Link to="/static-analysis/history">Return to the first page</Link></p>}</div>}
    {state.status === 'ready' && <>
      {state.data.items.length === 0 ? (offset === 0 ? <EmptyState icon="history" title="No saved static scans yet"
        description="Saved scans will appear here after an explicitly requested static analysis completes. No scan starts from this page."
        actionLabel={isAdmin ? 'New static scan' : undefined} actionTo={isAdmin ? '/static-analysis' : undefined} />
        : <div className="panel"><h3>No scans on this page</h3><p>The available history may have changed.</p><Link to="/static-analysis/history">Return to the first page</Link></div>)
        : <><p className="list-summary" role="status">Showing {offset + 1}–{offset + state.data.items.length} of {state.data.total} saved scans · newest first</p>
          <ol className="list-panel">{state.data.items.map(scan => <li className="list-row" key={scan.id}>
            <div className="list-row-heading"><h3 className="list-row-title"><Link to={`/static-analysis/history/${scan.id}?offset=${offset}`}>
              {scan.repository_owner}/{scan.repository_name} <span>#{scan.pr_number}</span></Link></h3>
              <div className="list-row-tags"><span className={`status-tag review-status${scan.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{scan.status}</span></div></div>
            <div className="list-row-meta"><span className="provider-chip">{scan.engine} · {scan.engine_version}</span><code>{scan.rules_version}</code>
              <span className={`count-pill${scan.finding_count ? '' : ' is-zero'}`}>{scan.finding_count} head · {scan.baseline_status === 'available' ? `${scan.baseline_finding_count} baseline` : 'baseline unavailable'}</span>
              <ReviewTimestamp value={scan.created_at} /></div>
            {scan.status !== 'completed' && <p className="list-row-note">Incomplete coverage. Open the saved scan for warnings and skipped files.</p>}
          </li>)}</ol></>}
      {(state.data.total > state.data.limit || offset > 0) && <nav className="history-pagination" aria-label="Static scan history pagination">
        <button className="button-secondary" disabled={offset === 0} onClick={() => setSearch({ offset: String(Math.max(0, offset - state.data.limit)) })}>Previous</button>
        <span className="muted">Page {Math.floor(offset / state.data.limit) + 1} of {Math.max(1, Math.ceil(state.data.total / state.data.limit))}</span>
        <button className="button-secondary" disabled={offset + state.data.limit >= state.data.total || offset + state.data.limit > 100000}
          onClick={() => setSearch({ offset: String(offset + state.data.limit) })}>Next</button>
      </nav>}
    </>}
  </section>
}
