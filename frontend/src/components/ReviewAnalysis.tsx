import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { AnalysisRequestError, analyzePullRequest } from '../api/reviews'
import type { AnalysisResponse, ReviewProvider } from '../api/reviews'

export default function ReviewAnalysis({ url }: { url: string }) {
  const [provider, setProvider] = useState<ReviewProvider>('openai')
  const providerName = provider === 'gemini' ? 'Google Gemini' : provider === 'claude' ? 'Claude' : 'OpenAI'
  const [review, setReview] = useState<AnalysisResponse | null>(null)
  const [savedPath, setSavedPath] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<AnalysisRequestError | null>(null)
  const controller = useRef<AbortController | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; controller.current?.abort() }
  }, [])

  async function analyze() {
    if (loading || review) return
    const request = new AbortController()
    controller.current = request
    const timeout = window.setTimeout(() => request.abort(), 120_000)
    setLoading(true)
    setError(null)
    try {
      const result = await analyzePullRequest(url, request.signal, provider)
      if (mounted.current) { setReview(result.review); setSavedPath(result.savedPath) }
    } catch (failure) {
      if (mounted.current) setError(failure instanceof AnalysisRequestError
        ? failure : new AnalysisRequestError('Analysis could not be completed.'))
    } finally {
      window.clearTimeout(timeout)
      if (mounted.current) setLoading(false)
    }
  }

  return (
    <section className="ai-analysis" aria-labelledby="ai-analysis-title">
      <h4 id="ai-analysis-title">AI code review</h4>
      <p className="input-help">Analyze selected public changed-code patches with one provider. The backend re-fetches the PR and applies server-side file and diff limits; changes may have updated since retrieval. API charges may apply. Requires approval and server-side enabling; never runs automatically.</p>
      <label className="provider-label" htmlFor="review-provider">AI provider</label>
      <select id="review-provider" className="provider-select" value={provider} disabled={loading || review !== null}
        onChange={event => { setProvider(event.target.value as ReviewProvider); setError(null) }}>
        <option value="openai">OpenAI</option><option value="claude">Claude (Anthropic)</option><option value="gemini">Google Gemini</option>
      </select>
      <button className="button-primary analysis-button" type="button" onClick={() => void analyze()}
        disabled={loading || review !== null}>
        {loading ? `Analyzing with ${providerName}…` : `Analyze with ${providerName}`}
      </button>
      {loading && <p role="status">Reviewing changed code. Please wait; repeated requests are limited.</p>}
      {error && <div className="pr-error" role="alert"><p>{error.message}</p>
        {error.skippedFiles.length > 0 && <ul>{error.skippedFiles.map((file) => <li key={file.file_path}><code>{file.file_path}</code>: {file.reason}</li>)}</ul>}
      </div>}
      {review && <div className="analysis-result">
        <p className="analysis-disclaimer" role="status">{review.disclaimer}</p>
        <h4>Review summary</h4>
        <p className="analysis-summary">{review.summary}</p>
        <p className="input-help">Provider: {providerName} · Model: <code>{review.model}</code> · {review.coverage.analyzed_files.length} of {review.coverage.total_files} files analyzed · {review.coverage.diff_characters.toLocaleString()} diff characters</p>
        {review.usage && <p className="input-help">Tokens — input: {review.usage.input_tokens.toLocaleString()} · output: {review.usage.output_tokens.toLocaleString()} · total: {review.usage.total_tokens.toLocaleString()}</p>}
        <div className={review.coverage.partial ? 'pr-warning' : 'analysis-coverage'}>
          <strong>{review.coverage.partial ? 'Partial PR analysis' : 'Analysis scope'}</strong>
          <p>Only supplied diffs were reviewed; unchanged code and omitted context were not analyzed.</p>
          <details><summary>View analyzed files</summary><ul>{review.coverage.analyzed_files.map((file) => <li key={file}><code>{file}</code></li>)}</ul></details>
          {review.coverage.files_not_retrieved > 0 && <p>{review.coverage.files_not_retrieved} file(s) could not be retrieved from GitHub.</p>}
          {review.coverage.skipped_files.length > 0 && <><h5>Skipped files</h5><ul>{review.coverage.skipped_files.map((file) => <li key={file.file_path}><code>{file.file_path}</code>: {file.reason}</li>)}</ul></>}
          {review.coverage.warnings.length > 0 && <ul>{review.coverage.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        </div>
        <h4>AI-generated findings ({review.findings.length})</h4>
        {review.findings.length === 0 && <p>No significant issues were identified in the analyzed diffs. This does not establish that the PR is defect-free.</p>}
        <ul className="analysis-findings">{review.findings.map((finding, index) => (
          <li key={index}>
            <details>
              <summary><span className={`severity severity--${finding.severity.toLowerCase()}`}>{finding.severity}</span> <strong>{finding.title}</strong></summary>
              <p className="input-help"><code>{finding.file_path}</code> · {finding.category}{finding.diff_line !== null && ` · Diff line ${finding.diff_line} (patch position, not source line)`}</p>
              <h5>Why it matters</h5><p>{finding.explanation}</p>
              <h5>Recommended fix</h5><p>{finding.recommended_fix}</p>
            </details>
          </li>
        ))}</ul>
        <p>{savedPath ? <Link className="text-link" to={savedPath}>Open saved review →</Link>
          : <span className="input-help">A saved-review link was not provided. Check <Link to="/reviews/history">Review History</Link> before considering another analysis.</span>}</p>
      </div>}
    </section>
  )
}
