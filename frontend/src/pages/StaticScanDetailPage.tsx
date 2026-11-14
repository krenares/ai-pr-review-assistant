import { useCallback } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { fetchSavedStaticScan, isStaticScanId, staticScanDisplay } from '../api/staticHistory'
import StaticAnalysisResults from '../components/StaticAnalysisResults'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

export default function StaticScanDetailPage() {
  const { scanId = '' } = useParams()
  const [search] = useSearchParams()
  const load = useCallback((signal: AbortSignal) => fetchSavedStaticScan(scanId, signal), [scanId])
  const { state, refresh } = useHistoryResource(`static-scan:${scanId}`, load)
  return <section className="saved-review" aria-labelledby="saved-static-title">
    <div className="history-toolbar"><div className="page-introduction">
      <Link className="text-link" to={`/static-analysis/history${search.size ? `?${search}` : ''}`}>← Scan History</Link>
      <h2 id="saved-static-title">Saved Static Scan</h2><p>This is a saved result. Opening or refreshing this page never starts a new scan.</p></div>
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button></div>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved static scan…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>{!isStaticScanId(scanId) ? 'Invalid scan address' : state.error.status === 404 ? 'Scan not found' : 'Could not load saved scan'}</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <><p className="input-help">Saved <ReviewTimestamp value={state.data.created_at} /></p>
      <StaticAnalysisResults result={staticScanDisplay(state.data)} showSavedLink={false} /></>}
  </section>
}
