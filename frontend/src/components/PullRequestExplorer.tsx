import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { fetchPullRequest } from '../api/pullRequests'
import type { PullRequest } from '../api/pullRequests'
import ReviewAnalysis from './ReviewAnalysis'
import type { Policy } from '../api/allowances'

export default function PullRequestExplorer({policy,onReviewAttempted}:{policy?:Policy;onReviewAttempted?:()=>void}={}) {
  const [url, setUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<PullRequest | null>(null)
  const controller = useRef<AbortController | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    controller.current?.abort()
    const requestController = new AbortController()
    controller.current = requestController
    const timeout = window.setTimeout(() => requestController.abort(), 120_000)
    setLoading(true)
    setError(null)
    setResult(null)
    try {
      setResult(await fetchPullRequest(url.trim(), requestController.signal))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not retrieve this pull request.')
    } finally {
      window.clearTimeout(timeout)
      setLoading(false)
    }
  }

  return (
    <section className="pr-explorer" aria-labelledby="explorer-title">
      <form className="panel explorer-form" onSubmit={handleSubmit}>
        <h3 id="explorer-title" className="step-title"><span className="step-number" aria-hidden="true">1</span>Pull request</h3>
        <label htmlFor="pr-url">GitHub pull request URL</label>
        <div className="pr-input-row">
          <input id="pr-url" type="url" required maxLength={2048}
            value={url} onChange={(event) => setUrl(event.target.value)}
            placeholder="https://github.com/owner/repository/pull/123"
            aria-describedby="pr-url-help" disabled={loading} />
          <button type="submit" disabled={loading || !url.trim()}>
            {loading ? 'Fetching…' : 'Fetch Pull Request'}
          </button>
        </div>
        <p className="input-help" id="pr-url-help">Paste the main PR URL. Private repositories require a GitHub connection in Account settings.</p>
        {loading && <p role="status" className="muted">Retrieving pull request details and changed files…</p>}
        {error && <p className="pr-error" role="alert">{error}</p>}
      </form>
      {result && (
        <div className="pr-result">
          <article className="panel">
            <p className="sr-only" role="status">Pull request loaded.</p>
            <p className="eyebrow pr-repository">{result.repository}</p>
            <h3 className="pr-title">#{result.number} · {result.title}</h3>
            <p className="pr-metadata"><span className="status-tag">{result.state}</span> by {result.author} · <code>{result.source_branch}</code> → <code>{result.target_branch}</code></p>
            <dl className="stat-row">
              <div><dt>Files changed</dt><dd>{result.changed_files}</dd></div>
              <div><dt>Additions</dt><dd className="pr-additions">+{result.additions}</dd></div>
              <div><dt>Deletions</dt><dd className="pr-deletions">−{result.deletions}</dd></div>
              <div><dt>Changed lines (added + removed)</dt><dd>{result.change_metrics?.changed_lines?.toLocaleString() ?? 'Unavailable'}</dd></div>
            </dl>
            {result.change_metrics && <p className="input-help">{result.change_metrics.note} Patch coverage: {result.change_metrics.patch_coverage}.</p>}
            {result.incomplete && (
              <aside className="notice notice--warning" aria-label="Incomplete results">
                <strong>Some results are incomplete</strong>
                <p>{result.files_omitted} file(s) omitted from the list.</p>
                <ul>{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
              </aside>
            )}
            <details className="disclosure"><summary>PR description</summary><p className="pr-description">{result.description || 'No description provided.'}</p></details>
          </article>
          <div className="panel">
            <h3 className="step-title"><span className="step-number" aria-hidden="true">2</span>AI review</h3>
            <ReviewAnalysis key={`${result.repository}#${result.number}`}
              url={`https://github.com/${result.repository}/pull/${result.number}`} policy={policy} onReviewAttempted={onReviewAttempted} />
          </div>
          <section className="panel" aria-labelledby="changed-files-title">
            <div className="section-heading"><h3 id="changed-files-title">Changed files ({result.files.length} of {result.changed_files})</h3>
              <span className="muted">Diffs supplied by GitHub; large files may be incomplete</span></div>
            {result.files.length === 0 && <p>No changed files are available.</p>}
            <ul className="pr-files">
              {result.files.map((file) => (
                <li key={file.filename}>
                  <div className="pr-file-heading">
                    <code>{file.filename}</code>
                    <span>{file.status} · <span className="pr-additions">+{file.additions}</span> / <span className="pr-deletions">−{file.deletions}</span></span>
                  </div>
                  {file.patch ? (
                    <details>
                      <summary>View diff{file.patch_status === 'truncated' ? ' (truncated)' : ''}</summary>
                      <pre className="pr-diff" tabIndex={0}><code>{file.patch}</code></pre>
                    </details>
                  ) : <p className="input-help">{file.patch_status === 'omitted'
                    ? 'Diff omitted because the total patch limit was reached.'
                    : 'GitHub did not provide a diff for this file (for example, a binary or large file).'}</p>}
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </section>
  )
}
