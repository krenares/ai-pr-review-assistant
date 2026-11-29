import FindingCard from '../components/FindingCard'
import FindingLocation, { SavedPartialNotice } from '../components/FindingLocation'
import FindingSummary from '../components/FindingSummary'
import ModelIdentity from '../components/ModelIdentity'
import { useCallback } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { fetchSavedReview } from '../api/reviewHistory'
import ReviewTimestamp from '../components/ReviewTimestamp'
import useHistoryResource from '../hooks/useHistoryResource'
import PageHeader from '../components/PageHeader'
import { sortBySeverity } from '../components/ReviewStatus'

export default function ReviewDetailPage() {
  const { reviewId = '' } = useParams()
  const [search] = useSearchParams()
  const load = useCallback((signal: AbortSignal) => fetchSavedReview(reviewId, signal), [reviewId])
  const { state, refresh } = useHistoryResource(`review:${reviewId}`, load)
  return <section className="saved-review" aria-labelledby="saved-review-title">
    <PageHeader id="saved-review-title" title="Saved review" back={{ to: `/reviews/history${search.size ? `?${search}` : ''}`, label: 'Review History' }}
      description="Saved findings and recommendations. No new analysis.">
      <button className="button-secondary" onClick={refresh} disabled={state.status === 'loading'}>Refresh</button>
    </PageHeader>
    {state.status === 'loading' && <div className="panel" role="status">Loading saved review…</div>}
    {state.status === 'error' && <div className="panel" role="alert"><h3>{state.error.status === 404 ? 'Review not found' : 'Could not load saved review'}</h3>
      <p>{state.error.message}</p><button className="button-secondary" onClick={refresh}>Try again</button></div>}
    {state.status === 'ready' && <>
      <article className="panel saved-review-overview">
        <div className="card-heading"><div><h3>{state.data.repository_owner}/{state.data.repository_name} #{state.data.pr_number}</h3>
          <p className="muted card-subtitle">{state.data.provider === 'Gemini' ? 'Google Gemini' : state.data.provider} · <ReviewTimestamp value={state.data.created_at} /></p></div>
          <div className="card-heading-actions"><span className={`status-tag review-status${state.data.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{state.data.status}</span>
            <Link className="button-primary" to={`/reviews/history/${reviewId}/github-comments`}>Prepare GitHub Comments</Link></div></div>
        <FindingSummary findings={state.data.findings} partial={state.data.is_partial} completed={state.data.status === 'completed'} />
        {state.data.is_partial && <SavedPartialNotice />}
        <h4 className="subheading">Summary</h4><p className="analysis-summary">{state.data.summary || 'No summary saved.'}</p>
        <p className="input-help">AI recommendations require developer verification.</p>
        <details className="disclosure"><summary>Model, usage & saved metadata</summary><dl className="settings-list">
          <div><dt>Provider / model</dt><dd>{state.data.provider === 'Gemini' ? 'Google Gemini' : state.data.provider} · <ModelIdentity actual={state.data.model_identifier} requested={state.data.requested_model_identifier} /></dd></div>
          <div><dt>Saved</dt><dd><ReviewTimestamp value={state.data.created_at} /></dd></div>
          <div><dt>Analysis scope</dt><dd>{state.data.files_analyzed} files · {state.data.diff_characters_analyzed.toLocaleString()} diff characters</dd></div>
          <div><dt>Input tokens</dt><dd>{state.data.input_tokens?.toLocaleString() ?? 'Not provided'}</dd></div>
          <div><dt>Output tokens</dt><dd>{state.data.output_tokens?.toLocaleString() ?? 'Not provided'}</dd></div>
        </dl><p>{state.data.disclaimer}</p></details>
      </article>
      <section className="panel saved-review-section" aria-labelledby="saved-findings-title">
        <h3 id="saved-findings-title">AI-generated findings ({state.data.findings.length})</h3>
        {state.data.findings.length === 0 && <p className="muted">No significant issues were identified in the analyzed changes. This does not establish that the PR is defect-free.</p>}
        <ul className="analysis-findings">{sortBySeverity(state.data.findings).map(finding => <FindingCard key={finding.id} severity={finding.severity} title={finding.title} path={finding.file_path} category={finding.category} location={<FindingLocation line={finding.line_number} kind="source" />} explanation={finding.explanation} fix={finding.recommendation} />)}</ul>
      </section>
      <section className="panel saved-review-section" aria-labelledby="saved-files-title">
        <div className="section-heading"><h3 id="saved-files-title">Reviewed files ({state.data.reviewed_files.length})</h3>
          <span className="muted">Saved coverage only; original diffs are unavailable</span></div>
        {state.data.reviewed_files.length === 0 && <p>No file coverage records were saved.</p>}
        <ul className="pr-files">{state.data.reviewed_files.map(file => <li key={file.id}>
          <div className="pr-file-heading"><code>{file.file_path}</code><span className={`status-tag ${file.analyzed ? 'status-tag--success' : 'status-tag--warning'}`}>{file.analyzed ? 'Analyzed' : 'Skipped'}</span></div>
          {!file.analyzed && <p className="input-help">{file.skip_reason || 'No skip reason was saved.'}</p>}
        </li>)}</ul>
      </section>
    </>}
  </section>
}
