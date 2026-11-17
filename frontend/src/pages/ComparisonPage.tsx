import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { ComparisonError, comparisonQuery, fetchComparison } from '../api/comparison'
import type { ComparisonResponse } from '../api/comparison'
import ComparisonResults from '../components/ComparisonResults'

export type ComparisonState = { status: 'idle' | 'loading' } | { status: 'error' | 'empty'; message: string }
  | { status: 'ready'; data: ComparisonResponse }

export function ComparisonContent({ state }: { state: ComparisonState }) {
  if (state.status === 'loading') return <div className="panel" role="status">Loading saved model reviews…</div>
  if (state.status === 'error') return <div className="panel pr-error" role="alert">{state.message}</div>
  if (state.status === 'empty') return <div className="panel" role="status"><h3>No saved reviews</h3><p>{state.message}</p><p>Comparison reads completed reviews only. It never starts a new analysis.</p></div>
  if (state.status === 'ready') return <ComparisonResults data={state.data} />
  return <div className="panel"><h3>Choose a pull request</h3><p>Enter a repository and PR number to compare its saved reviews. No AI requests will be made.</p></div>
}

export default function ComparisonPage() {
  const [repository, setRepository] = useState('')
  const [number, setNumber] = useState('')
  const [validation, setValidation] = useState<string | null>(null)
  const [state, setState] = useState<ComparisonState>({ status: 'idle' })
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try { comparisonQuery(repository, number) } catch (error) {
      setValidation(error instanceof Error ? error.message : 'Check your inputs.')
      return
    }
    setValidation(null)
    controller.current?.abort()
    const request = new AbortController()
    controller.current = request
    setState({ status: 'loading' })
    try {
      const data = await fetchComparison(repository, number, request.signal)
      if (!request.signal.aborted) setState({ status: 'ready', data })
    } catch (error) {
      if (!request.signal.aborted) setState({ status: error instanceof ComparisonError && error.status === 404 ? 'empty' : 'error',
        message: error instanceof Error ? error.message : 'Could not load comparison.' })
    }
  }
  const loading = state.status === 'loading'
  return <section aria-labelledby="comparison-title" className="comparison-page">
    <div className="page-introduction"><h2 id="comparison-title">AI Model Comparison</h2>
      <p>Compare the latest completed, saved review from each provider for the same GitHub pull request.</p>
      <Link className="text-link" to={state.status === 'ready'
        ? `/quality-assessment?repository=${encodeURIComponent(state.data.repository)}&pr_number=${state.data.pr_number}`
        : '/quality-assessment'}>Combined Quality Assessment</Link></div>
    <form className="panel comparison-form" onSubmit={submit} noValidate aria-label="Select pull request">
      <div><label htmlFor="comparison-repository">Repository (owner/repo)</label>
        <input id="comparison-repository" value={repository} onChange={e => setRepository(e.target.value)}
          placeholder="owner/repo" maxLength={201} required disabled={loading} aria-describedby="comparison-help comparison-validation" aria-invalid={validation ? true : undefined} /></div>
      <div><label htmlFor="comparison-number">Pull request number</label>
        <input id="comparison-number" value={number} onChange={e => setNumber(e.target.value)}
          inputMode="numeric" placeholder="1" maxLength={10} required disabled={loading} aria-describedby="comparison-help comparison-validation" aria-invalid={validation ? true : undefined} /></div>
      <button type="submit" className="button-secondary" disabled={loading}>{loading ? 'Loading…' : 'Compare saved reviews'}</button>
      <p id="comparison-help" className="input-help">Read-only comparison. This action never initiates AI analysis.</p>
      <div id="comparison-validation">{validation && <p className="pr-error" role="alert">{validation}</p>}</div>
    </form>
    <div aria-busy={loading}><ComparisonContent state={state} /></div>
  </section>
}
