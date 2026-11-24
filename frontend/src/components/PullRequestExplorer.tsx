import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { fetchPullRequest } from '../api/pullRequests'
import type { PullRequest } from '../api/pullRequests'
import ReviewAnalysis from './ReviewAnalysis'

export default function PullRequestExplorer() {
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
      <h2 id="explorer-title">Pull Request Explorer</h2>
      <p className="explorer-description">Explore the changes in a public GitHub pull request, then optionally request an OpenAI, Claude, or Google Gemini code review.</p>
      <form onSubmit={handleSubmit}>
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
        <p className="input-help" id="pr-url-help">Public repositories only. Use the main pull request URL without a query or fragment.</p>
      </form>
      {loading && <p role="status">Retrieving pull request details and changed files…</p>}
      {error && <p className="pr-error" role="alert">{error}</p>}
      {result && (
        <div className="pr-result">
          <p className="input-help" role="status">Pull request retrieved successfully.</p>
          <p className="eyebrow pr-repository">{result.repository}</p>
          <h3 className="pr-title">#{result.number} · {result.title}</h3>
          <p className="pr-metadata">{result.state} · by {result.author}</p>
          <p className="pr-branches"><code>{result.source_branch}</code> → <code>{result.target_branch}</code></p>
          <dl className="pr-stats">
            <div><dt>Files changed</dt><dd>{result.changed_files}</dd></div>
            <div><dt>Additions</dt><dd className="pr-additions">+{result.additions}</dd></div>
            <div><dt>Deletions</dt><dd className="pr-deletions">−{result.deletions}</dd></div>
            <div><dt>Changed lines (added + removed)</dt><dd>{result.change_metrics?.changed_lines?.toLocaleString() ?? 'Unavailable'}</dd></div>
          </dl>
          {result.change_metrics && <p className="input-help">{result.change_metrics.note} Patch coverage: {result.change_metrics.patch_coverage}.</p>}
          <h4>Description</h4>
          <p className="pr-description">{result.description || 'No description provided.'}</p>
          <ReviewAnalysis key={`${result.repository}#${result.number}`}
            url={`https://github.com/${result.repository}/pull/${result.number}`} />
          {result.incomplete && (
            <aside className="pr-warning" aria-label="Incomplete results">
              <strong>Some results are incomplete</strong>
              <p>{result.files_omitted} file(s) omitted from the list.</p>
              <ul>{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
            </aside>
          )}
          <h4>Changed files ({result.files.length} of {result.changed_files})</h4>
          <p className="input-help">Diffs are supplied by GitHub and may be incomplete for large files.</p>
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
        </div>
      )}
    </section>
  )
}
