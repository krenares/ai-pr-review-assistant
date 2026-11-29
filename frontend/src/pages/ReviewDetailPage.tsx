import FindingLocation, { SavedPartialNotice } from '../components/FindingLocation'
import FindingSummary from '../components/FindingSummary'
import ModelIdentity from '../components/ModelIdentity'
import { useCallback } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { fetchSavedReview } from '../api/reviewHistory'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'

export default function ReviewDetailPage() {
  const { reviewId = '' } = useParams()
  const [search] = useSearchParams()
  const load = useCallback((signal: AbortSignal) => fetchSavedReview(reviewId, signal), [reviewId])
  const { state, refresh } = useHistoryResource(`review:${reviewId}`, load)
  return <section className="saved-review" aria-labelledby="saved-review-title">
    <div className="history-toolbar"><div className="page-introduction">
      <Link className="text-link" to={`/reviews/history${search.size ? `?${search}` : ''}`}>← Review History</Link>
      <h2 id="saved-review-title">Saved review</h2><p>This is a saved result. Opening or refreshing this page never runs AI analysis.</p>
    </div><button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button></div>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved review…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>{state.error.status === 404 ? 'Review not found' : 'Could not load saved review'}</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      <article className="panel saved-review-overview">
        <div className="history-card-heading"><h3>{state.data.repository_owner}/{state.data.repository_name} #{state.data.pr_number}</h3>
          <span className={`status-tag review-status${state.data.status === 'completed' ? ' available' : ''}`}>{state.data.status}</span></div>
        <p className="analysis-disclaimer">{state.data.disclaimer}</p>
        <p><Link className="button-secondary" to={`/reviews/history/${reviewId}/github-comments`}>Prepare GitHub Comments</Link></p>
        <h3>Review summary</h3><p className="analysis-summary">{state.data.summary || 'No summary saved.'}</p>
        <dl className="settings-list">
          <div><dt>Provider / model</dt><dd>{state.data.provider === 'Gemini' ? 'Google Gemini' : state.data.provider} · <ModelIdentity actual={state.data.model_identifier} requested={state.data.requested_model_identifier} /></dd></div>
          <div><dt>Saved</dt><dd><ReviewTimestamp value={state.data.created_at} /></dd></div>
          <div><dt>Analysis scope</dt><dd>{state.data.files_analyzed} files · {state.data.diff_characters_analyzed.toLocaleString()} diff characters</dd></div>
          <div><dt>Input tokens</dt><dd>{state.data.input_tokens?.toLocaleString() ?? 'Not provided'}</dd></div>
          <div><dt>Output tokens</dt><dd>{state.data.output_tokens?.toLocaleString() ?? 'Not provided'}</dd></div>
        </dl>
        {state.data.is_partial && <SavedPartialNotice />}
      </article>
      <section className="panel saved-review-section" aria-labelledby="saved-findings-title">
        <h3 id="saved-findings-title">AI-generated findings ({state.data.findings.length})</h3>
        {state.data.findings.length === 0 && <p>No significant issues were identified in the analyzed changes. This does not establish that the PR is defect-free.</p>}
        <FindingSummary findings={state.data.findings} partial={state.data.is_partial} />
        <ul className="analysis-findings">{state.data.findings.map(finding => <li key={finding.id}><details>
          <summary><span className={`severity severity--${finding.severity.toLowerCase()}`}>{finding.severity}</span><strong>{finding.title}</strong></summary>
          <p className="input-help"><code>{finding.file_path}</code> · {finding.category} · <FindingLocation line={finding.line_number} kind="source" /></p>
          <h4>Why it matters</h4><p>{finding.explanation}</p>
          <h4>Recommended fix</h4><p>{finding.recommendation}</p>
        </details></li>)}</ul>
      </section>
      <section className="panel saved-review-section" aria-labelledby="saved-files-title">
        <h3 id="saved-files-title">Reviewed files ({state.data.reviewed_files.length})</h3>
        <p className="input-help">Raw diffs are not stored. Only the saved analysis coverage is shown.</p>
        {state.data.reviewed_files.length === 0 && <p>No file coverage records were saved.</p>}
        <ul className="pr-files">{state.data.reviewed_files.map(file => <li key={file.id}>
          <div className="pr-file-heading"><code>{file.file_path}</code><span className="status-tag">{file.analyzed ? 'Analyzed' : 'Skipped'}</span></div>
          {!file.analyzed && <p className="input-help">{file.skip_reason || 'No skip reason was saved.'}</p>}
        </li>)}</ul>
      </section>
    </>}
  </section>
}
