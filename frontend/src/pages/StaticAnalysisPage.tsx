import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { runStaticAnalysis, staticAnalysisInput, StaticAnalysisError } from '../api/staticAnalysis'
import type { StaticAnalysisResult } from '../api/staticAnalysis'
import StaticAnalysisResults from '../components/StaticAnalysisResults'

export type StaticAnalysisState = { status: 'idle' | 'loading' } | { status: 'error'; message: string }
  | { status: 'ready'; result: StaticAnalysisResult }

export function StaticAnalysisContent({ state }: { state: StaticAnalysisState }) {
  if (state.status === 'loading') return <div className="panel" role="status"><h3>Running static analysis…</h3>
    <p>Retrieving complete files at pinned revisions, running local Semgrep rules, and saving the result. This can take up to two minutes.</p>
    <p className="input-help">Live progress percentages are not available. No AI provider is being called. Please avoid duplicate scans.</p></div>
  if (state.status === 'error') return <div className="panel pr-error" role="alert"><h3>Static analysis could not be displayed</h3><p>{state.message}</p></div>
  if (state.status === 'ready') return <StaticAnalysisResults result={state.result} />
  return <div className="panel"><h3>Ready when you are</h3><p>Enter a public GitHub repository and PR number, then explicitly run a scan. No scan starts on page load.</p></div>
}

export default function StaticAnalysisPage() {
  const [repository, setRepository] = useState('')
  const [number, setNumber] = useState('')
  const [validation, setValidation] = useState<string | null>(null)
  const [state, setState] = useState<StaticAnalysisState>({ status: 'idle' })
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (controller.current) return
    try { staticAnalysisInput(repository, number) } catch (error) {
      setValidation(error instanceof Error ? error.message : 'Check the repository and PR number.')
      return
    }
    setValidation(null)
    const request = new AbortController()
    controller.current = request
    setState({ status: 'loading' })
    try {
      const result = await runStaticAnalysis(repository, number, request.signal)
      if (!request.signal.aborted) setState({ status: 'ready', result })
    } catch (error) {
      if (!request.signal.aborted) setState({ status: 'error', message: error instanceof StaticAnalysisError
        ? error.message : 'Could not complete static analysis. Avoid immediately rerunning this scan.' })
    } finally {
      if (controller.current === request) controller.current = null
    }
  }
  const loading = state.status === 'loading'
  return <section className="static-analysis-page" aria-labelledby="static-analysis-title">
    <div className="page-introduction"><h2 id="static-analysis-title">Static Analysis</h2>
      <p>Run bounded local Semgrep checks on a public pull request, independently of AI reviews. Completed scan results are saved to PostgreSQL.</p>
      <Link className="text-link" to="/static-analysis/history">Scan History</Link></div>
    <form className="panel comparison-form" noValidate onSubmit={submit} aria-label="Run static analysis">
      <div><label htmlFor="static-repository">Repository (owner/repo)</label>
        <input id="static-repository" value={repository} onChange={e => setRepository(e.target.value)} required maxLength={201}
          placeholder="e.g. owner/repository" disabled={loading} aria-invalid={validation ? true : undefined} aria-describedby="static-input-help static-validation" /></div>
      <div><label htmlFor="static-number">Pull request number</label>
        <input id="static-number" value={number} onChange={e => setNumber(e.target.value)} required maxLength={32} inputMode="numeric"
          placeholder="e.g. 1" disabled={loading} aria-invalid={validation ? true : undefined} aria-describedby="static-input-help static-validation" /></div>
      <button type="submit" className="button-secondary" disabled={loading}>{loading ? 'Running…' : 'Run Static Analysis'}</button>
      <p id="static-input-help" className="input-help">Public repositories only. This action retrieves source through GitHub and runs trusted local rules. It never initiates AI analysis.</p>
      <div id="static-validation">{validation && <p className="pr-error" role="alert">{validation}</p>}</div>
    </form>
    <div aria-busy={loading}><StaticAnalysisContent state={state} /></div>
  </section>
}
