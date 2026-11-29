import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import PageHeader from '../components/PageHeader'
import { Link, useSearchParams } from 'react-router'
import { comparisonQuery } from '../api/comparison'
import { fetchQualityAssessment, QualityAssessmentError } from '../api/qualityAssessment'
import type { QualityAssessment } from '../api/qualityAssessment'
import QualityAssessmentResults from '../components/QualityAssessmentResults'

export type QualityState = { status: 'idle' | 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: QualityAssessment }
export function QualityContent({ state }: { state: QualityState }) {
  if (state.status === 'loading') return <div className="panel" role="status">Loading saved AI and static-analysis results…</div>
  if (state.status === 'error') return <div className="panel pr-error" role="alert">{state.message}</div>
  if (state.status === 'ready') return <QualityAssessmentResults data={state.data} />
  return <div className="panel empty-panel"><h3>Choose a pull request</h3><p className="muted">Select a repository and PR to see its saved evidence.</p></div>
}

export default function QualityAssessmentPage() {
  const [search] = useSearchParams()
  const [repository, setRepository] = useState(search.get('repository') ?? '')
  const [number, setNumber] = useState(search.get('pr_number') ?? '')
  const [validation, setValidation] = useState<string | null>(null)
  const [state, setState] = useState<QualityState>({ status: 'idle' })
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (controller.current) return
    try { comparisonQuery(repository, number) } catch (error) {
      setValidation(error instanceof Error ? error.message : 'Check your inputs.'); return
    }
    setValidation(null)
    const request = new AbortController(); controller.current = request
    setState({ status: 'loading' })
    try {
      const data = await fetchQualityAssessment(repository, number, request.signal)
      if (!request.signal.aborted) setState({ status: 'ready', data })
    } catch (error) {
      if (!request.signal.aborted) setState({ status: 'error', message: error instanceof QualityAssessmentError ? error.message : 'Could not load saved quality assessment.' })
    } finally { if (controller.current === request) controller.current = null }
  }
  const loading = state.status === 'loading'
  return <section className="saved-review" aria-labelledby="quality-title">
    <PageHeader id="quality-title" title="Combined Assessment" description="Saved AI reviews and static findings for one pull request, each with its original source and coverage.">
      <Link className="button-secondary" to="/comparison">AI Comparison</Link>
    </PageHeader>
    <form className="panel comparison-form" noValidate onSubmit={submit} aria-label="Load saved quality assessment">
      <div><label htmlFor="quality-repository">Repository (owner/repo)</label><input id="quality-repository" value={repository}
        onChange={e => setRepository(e.target.value)} required maxLength={201} placeholder="e.g. owner/repository" disabled={loading}
        aria-invalid={validation ? true : undefined} aria-describedby="quality-help quality-validation" /></div>
      <div><label htmlFor="quality-number">Pull request number</label><input id="quality-number" value={number}
        onChange={e => setNumber(e.target.value)} required maxLength={32} inputMode="numeric" placeholder="e.g. 1" disabled={loading}
        aria-invalid={validation ? true : undefined} aria-describedby="quality-help quality-validation" /></div>
      <button className="button-primary" type="submit" disabled={loading}>{loading ? 'Loading…' : 'Load Saved Assessment'}</button>
      <p className="input-help" id="quality-help">Saved results only. No new reviews or scans.</p>
      <div id="quality-validation">{validation && <p className="pr-error" role="alert">{validation}</p>}</div>
    </form>
    <div aria-busy={loading}><QualityContent state={state} /></div>
  </section>
}
