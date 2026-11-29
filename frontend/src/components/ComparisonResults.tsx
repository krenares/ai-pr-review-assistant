import ReviewStatus, { sortBySeverity } from './ReviewStatus'
import FindingCard from './FindingCard'
import FindingLocation, { SavedPartialNotice } from './FindingLocation'
import ModelIdentity from './ModelIdentity'
import { Link } from 'react-router'
import { providerNames, providers } from '../api/comparison'
import type { ComparisonResponse, ComparisonReview } from '../api/comparison'
import { useAuth } from '../auth/AuthContext'
import ReviewTimestamp from './ReviewTimestamp'

const metric = (value: number | null) => value?.toLocaleString() ?? 'Not stored'

function SavedComparison({ review }: { review: ComparisonReview }) {
  const { isAdmin } = useAuth()
  return <>
    <div className="comparison-card-meta">
      <p className="comparison-model"><ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} /></p>
      <p className="muted"><ReviewTimestamp value={review.created_at} /></p>
    </div>
    <ReviewStatus severities={review.findings.map(f => f.severity)} coverage={review.coverage.is_partial ? 'partial' : 'unknown'} scope="Saved AI review" />
    <h4>Summary</h4><p className="analysis-summary">{review.summary || 'No summary saved.'}</p>
    <h4>Findings ({review.finding_count})</h4>
    {review.finding_count === 0 && <p className="muted">No significant issues identified in the analyzed changes. This does not establish that the PR is defect-free.</p>}
    <ul className="analysis-findings">{sortBySeverity(review.findings).map(f => <FindingCard key={f.id} severity={f.severity} title={f.title} path={f.file_path} category={f.category} location={<FindingLocation line={f.line_number} kind="source" />} explanation={f.explanation} fix={f.recommendation} />)}</ul>
    {review.coverage.is_partial && <SavedPartialNotice />}
    <details className="disclosure"><summary>Usage & coverage</summary>
      <dl className="comparison-metrics">
        <div><dt>Input tokens</dt><dd>{metric(review.usage.input_tokens)}</dd></div>
        <div><dt>Output tokens</dt><dd>{metric(review.usage.output_tokens)}</dd></div>
        <div><dt>Total (stored input + output)</dt><dd>{metric(review.usage.total_tokens)}</dd></div>
        <div><dt>Thinking</dt><dd>Not stored</dd></div>
        <div><dt>Estimated cost</dt><dd>Not stored</dd></div>
        <div><dt>Files analyzed</dt><dd>{review.coverage.files_analyzed}</dd></div>
        <div><dt>Diff characters</dt><dd>{review.coverage.diff_characters_analyzed.toLocaleString()}</dd></div>
      </dl>
      <p className="input-help">Total PR files and coverage percentage are not stored. Saved records may not list every omitted file.</p>
      {review.coverage.file_details_status === 'not_recorded' ? <p>File coverage details not recorded.</p> : <>
        <h4>Reviewed and skipped files ({review.coverage.reviewed_files.length})</h4>
        <ul className="pr-files">{review.coverage.reviewed_files.map(f => <li key={f.id}><code>{f.file_path}</code>
          <p className="muted">{f.analyzed ? 'Analyzed' : `Skipped: ${f.skip_reason || 'No reason saved.'}`}</p></li>)}</ul>
      </>}
    </details>
    <div className="card-actions">
      <Link className="button-secondary" to={`/reviews/history/${review.review_id}`}>Open saved review</Link>
      {isAdmin && <Link className="text-link" to={`/reviews/history/${review.review_id}/github-comments`}>Prepare GitHub Comments</Link>}
    </div>
  </>
}

export default function ComparisonResults({ data, compact = false }: { data: ComparisonResponse; compact?: boolean }) {
  return <section className="results-section" aria-labelledby="comparison-result-title">
    <div className="section-heading"><h3 id="comparison-result-title">{compact ? 'Saved AI reviews' : `${data.repository} #${data.pr_number}`}</h3>
      <span className="muted">{data.providers.filter(slot => slot.status === 'available').length} of {providers.length} providers</span></div>
    {!compact && <details className="disclosure"><summary>Comparison scope & limitations</summary><p>{data.disclaimer} Similar findings or severity labels do not establish agreement or accuracy.</p><ul>{data.limitations.map((text, i) => <li key={i}>{text}</li>)}</ul></details>}
    <div className="comparison-grid">{providers.map(provider => {
      const slot = data.providers.find(item => item.provider === provider)!
      return <article className={`panel comparison-card${slot.status === 'available' ? '' : ' comparison-card--missing'}`} key={provider} aria-labelledby={`provider-${provider}`}>
        <div className="card-heading"><h3 id={`provider-${provider}`}>{providerNames[provider]}</h3>
          {slot.status === 'available' ? <span className="status-tag review-status status-tag--success">{slot.review.status}</span> : <span className="status-tag">No saved review</span>}</div>
        {slot.status === 'available' ? <SavedComparison review={slot.review} />
          : <p className="muted">No completed saved review is available for this provider and pull request.</p>}
      </article>
    })}</div>
  </section>
}
