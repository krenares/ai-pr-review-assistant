import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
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
  return <div className="panel"><h3>Choose a pull request</h3><p>Load existing saved results to assess their recommendations together. No AI request or static scan will run.</p></div>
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
    <div className="page-introduction"><Link className="text-link" to="/comparison">← AI Comparison</Link>
      <h2 id="quality-title">Combined Software Quality Assessment</h2><p>Read the latest completed saved AI reviews and static scan for one repository and pull request.</p></div>
    <form className="panel comparison-form" noValidate onSubmit={submit} aria-label="Load saved quality assessment">
      <div><label htmlFor="quality-repository">Repository (owner/repo)</label><input id="quality-repository" value={repository}
        onChange={e => setRepository(e.target.value)} required maxLength={201} placeholder="e.g. owner/repository" disabled={loading}
        aria-invalid={validation ? true : undefined} aria-describedby="quality-help quality-validation" /></div>
      <div><label htmlFor="quality-number">Pull request number</label><input id="quality-number" value={number}
        onChange={e => setNumber(e.target.value)} required maxLength={32} inputMode="numeric" placeholder="e.g. 1" disabled={loading}
        aria-invalid={validation ? true : undefined} aria-describedby="quality-help quality-validation" /></div>
      <button className="button-secondary" type="submit" disabled={loading}>{loading ? 'Loading…' : 'Load Saved Assessment'}</button>
      <p className="input-help" id="quality-help">Read-only. This action never retrieves GitHub code, runs Semgrep, or calls an AI provider.</p>
      <div id="quality-validation">{validation && <p className="pr-error" role="alert">{validation}</p>}</div>
    </form>
    <div aria-busy={loading}><QualityContent state={state} /></div>
  </section>
}
