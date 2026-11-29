import { useCallback } from 'react'
import { useParams, useSearchParams } from 'react-router'
import { fetchSavedStaticScan, isStaticScanId, staticScanDisplay } from '../api/staticHistory'
import StaticAnalysisResults from '../components/StaticAnalysisResults'
import ReviewTimestamp from '../components/ReviewTimestamp'
import PageHeader from '../components/PageHeader'
import useHistoryResource from '../hooks/useHistoryResource'

export default function StaticScanDetailPage() {
  const { scanId = '' } = useParams()
  const [search] = useSearchParams()
  const load = useCallback((signal: AbortSignal) => fetchSavedStaticScan(scanId, signal), [scanId])
  const { state, refresh } = useHistoryResource(`static-scan:${scanId}`, load)
  return <section className="saved-review" aria-labelledby="saved-static-title">
    <PageHeader id="saved-static-title" title="Saved Static Scan" back={{ to: `/static-analysis/history${search.size ? `?${search}` : ''}`, label: 'Scan History' }}
      description={state.status === 'ready' ? <>Saved <ReviewTimestamp value={state.data.created_at} /> · no new scan.</> : 'Saved findings, revisions and coverage. No new scan.'}>
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
    </PageHeader>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved static scan…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>{!isStaticScanId(scanId) ? 'Invalid scan address' : state.error.status === 404 ? 'Scan not found' : 'Could not load saved scan'}</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <><StaticAnalysisResults result={staticScanDisplay(state.data)} showSavedLink={false} /></>}
  </section>
}
