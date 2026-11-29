import FindingLocation, { SavedPartialNotice } from './FindingLocation'
import ModelIdentity from './ModelIdentity'
import { Link } from 'react-router'
import { providerNames, providers, severities } from '../api/comparison'
import type { ComparisonResponse, ComparisonReview } from '../api/comparison'
import ReviewTimestamp from './ReviewTimestamp'

const metric = (value: number | null) => value?.toLocaleString() ?? 'Not stored'

function SavedComparison({ review }: { review: ComparisonReview }) {
  return <>
    <span className="status-tag available">Saved review · {review.status}</span>
    <p className="comparison-model"><ModelIdentity actual={review.model_identifier} requested={review.requested_model_identifier} /></p>
    <p className="input-help"><ReviewTimestamp value={review.created_at} /></p>
    <Link className="text-link" to={`/reviews/history/${review.review_id}`}>Open saved review</Link>
    <p><Link className="text-link" to={`/reviews/history/${review.review_id}/github-comments`}>Prepare GitHub Comments</Link></p>
    <h4>Summary</h4><p className="analysis-summary">{review.summary || 'No summary saved.'}</p>
    <h4>Findings ({review.finding_count})</h4>
    {review.finding_count === 0 && <p>No significant issues identified in the analyzed changes. This does not establish that the PR is defect-free.</p>}
    <dl className="comparison-severities" aria-label="Finding counts by severity">{severities.map(s => <div key={s}>
      <dt><span className={`severity severity--${s.toLowerCase()}`}>{s}</span></dt><dd>{review.finding_counts_by_severity[s]}</dd>
    </div>)}</dl>
    <ul className="analysis-findings">{review.findings.map(f => <li key={f.id}><details>
      <summary><span className={`severity severity--${f.severity.toLowerCase()}`}>{f.severity}</span><strong>{f.title}</strong></summary>
      <p className="input-help"><code>{f.file_path}</code> · {f.category} · <FindingLocation line={f.line_number} kind="source" /></p>
      <h5>Why it matters</h5><p>{f.explanation}</p><h5>Recommended fix</h5><p>{f.recommendation}</p>
    </details></li>)}</ul>
    <h4>Token usage</h4>
    <dl className="comparison-metrics">
      <div><dt>Input</dt><dd>{metric(review.usage.input_tokens)}</dd></div>
      <div><dt>Output</dt><dd>{metric(review.usage.output_tokens)}</dd></div>
      <div><dt>Total (stored input + output)</dt><dd>{metric(review.usage.total_tokens)}</dd></div>
      <div><dt>Thinking</dt><dd>Not stored</dd></div>
      <div><dt>Estimated cost</dt><dd>Not stored</dd></div>
    </dl>
    <h4>Analysis coverage</h4>
    <p>{review.coverage.files_analyzed} files analyzed · {review.coverage.diff_characters_analyzed.toLocaleString()} diff characters</p>
    {review.coverage.is_partial && <SavedPartialNotice />}
    <p className="input-help">Total PR files and coverage percentage are not stored. Saved records may not list every omitted file.</p>
    {review.coverage.file_details_status === 'not_recorded' ? <p>File coverage details not recorded.</p> : <details className="analysis-coverage">
      <summary>Reviewed and skipped files ({review.coverage.reviewed_files.length})</summary>
      <ul className="pr-files">{review.coverage.reviewed_files.map(f => <li key={f.id}><code>{f.file_path}</code>
        <p>{f.analyzed ? 'Analyzed' : `Skipped: ${f.skip_reason || 'No reason saved.'}`}</p></li>)}</ul>
    </details>}
  </>
}

export default function ComparisonResults({ data, compact = false }: { data: ComparisonResponse; compact?: boolean }) {
  return <section aria-labelledby="comparison-result-title">
    <h3 id="comparison-result-title">{compact ? 'Saved AI reviews' : `${data.repository} #${data.pr_number}`}</h3>
    {!compact && <><p className="analysis-disclaimer">{data.disclaimer} Similar findings or severity labels do not establish agreement or accuracy.</p>
      <aside className="pr-warning" aria-label="Comparison limitations"><strong>Compare scope before conclusions</strong>
        <ul>{data.limitations.map((text, i) => <li key={i}>{text}</li>)}</ul></aside></>}
    <div className="comparison-grid">{providers.map(provider => {
      const slot = data.providers.find(item => item.provider === provider)!
      return <article className="panel comparison-card" key={provider} aria-labelledby={`provider-${provider}`}>
        <h3 id={`provider-${provider}`}>{providerNames[provider]}</h3>
        {slot.status === 'available' ? <SavedComparison review={slot.review} /> : <>
          <span className="status-tag">No saved review</span><p>No completed saved review is available for this provider and pull request.</p>
        </>}
      </article>
    })}</div>
  </section>
}
