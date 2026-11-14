import { Link } from 'react-router'
import type { StaticDisplayResult, StaticDisplayFinding, RevisionSide } from '../api/staticAnalysis'
import ReviewTimestamp from './ReviewTimestamp'

function Findings({ items, side, available }: { items: StaticDisplayFinding[]; side: RevisionSide; available: boolean }) {
  return <section aria-labelledby={`static-${side}-findings`}>
    <h4 id={`static-${side}-findings`}>{side === 'head' ? 'Head' : 'Baseline'} findings ({items.length})</h4>
    {!available ? <p>Baseline unavailable. No baseline findings could be assessed.</p>
      : items.length === 0 && <p>No rule findings returned for this scope. This does not establish that the code is defect-free; check coverage and warnings.</p>}
    <ul className="analysis-findings">{items.map((item, i) => <li key={`${item.rule_id}:${item.file_path}:${item.start_line}:${i}`}>
      <details><summary><span className={item.severity ? `severity severity--${item.severity.toLowerCase()}` : 'status-tag'}>Normalized: {item.severity ?? 'Not provided'}</span>
        <code>{item.rule_id}</code></summary>
        <p><strong>Original scanner severity:</strong> {item.original_severity ?? 'Not provided'}</p>
        <p><code>{item.file_path}</code> · Line {item.start_line}, column {item.start_column} → line {item.end_line}, column {item.end_column}</p>
        <p>{item.message}</p>
        <p className="input-help">Coverage: {item.coverage_status === 'complete_file' ? 'Complete source file' : 'Parser or rule errors — incomplete analysis'}</p>
        <p className="input-help">Revision: <code>{item.analysis_revision}</code> · Change attribution not assessed.</p>
      </details>
    </li>)}</ul>
  </section>
}

export default function StaticAnalysisResults({ result, showSavedLink = true }: { result: StaticDisplayResult; showSavedLink?: boolean }) {
  const total = result.findings.length + result.baseline_findings.length
  return <section className="static-results" aria-labelledby="static-results-title">
    <article className="panel">
      <div className="history-card-heading"><h3 id="static-results-title">{result.repository} #{result.pr_number}</h3>
        <span className={`status-tag${result.status === 'completed' ? ' available' : ''}`}>{result.status}</span></div>
      {showSavedLink && <p><Link className="text-link" to={`/static-analysis/history/${result.scan_id}`}>Open saved scan</Link></p>}
      <p className="analysis-disclaimer">{result.disclaimer}</p>
      {result.status !== 'completed' && <aside className="pr-warning"><strong>{result.status === 'partial' ? 'Partial static analysis' : 'Complete head analysis unavailable'}</strong>
        <p>Review per-file coverage and warnings before interpreting findings.</p></aside>}
      <dl className="settings-list">
        <div><dt>Saved scan ID</dt><dd><code>{result.scan_id}</code></dd></div>
        <div><dt>Completed</dt><dd>{result.completed_at ? <ReviewTimestamp value={result.completed_at} /> : 'Not provided'}</dd></div>
        <div><dt>Started</dt><dd>{result.started_at ? <ReviewTimestamp value={result.started_at} /> : 'Not provided'}</dd></div>
        <div><dt>Analyzer</dt><dd>{result.engine} · {result.engine_version}</dd></div>
        <div><dt>Rule set</dt><dd><code>{result.rules_version}</code></dd></div>
        <div><dt>Rule-set SHA-256</dt><dd><code>{result.rules_sha256}</code></dd></div>
        <div><dt>Head repository</dt><dd>{result.head_repository}</dd></div>
        <div><dt>Head revision</dt><dd><code>{result.head_sha}</code></dd></div>
        <div><dt>Target revision</dt><dd><code>{result.base_sha}</code></dd></div>
        <div><dt>Comparison baseline</dt><dd>{result.baseline_sha ? <code>{result.baseline_sha}</code> : 'Unavailable'}</dd></div>
        <div><dt>Analysis duration</dt><dd>{result.duration_ms === null ? 'Not provided' : `${(result.duration_ms / 1000).toLocaleString(undefined, { maximumFractionDigits: 3 })} seconds`}</dd></div>
        <div><dt>Total finding reports</dt><dd>{total} ({result.findings.length} head + {result.baseline_findings.length} baseline)</dd></div>
        <div><dt>PR files / not retrieved</dt><dd>{result.changed_files} / {result.files_not_retrieved}</dd></div>
      </dl>
      <p className="input-help">Head and baseline reports may describe the same issue. This total is not a unique-defect count. New, pre-existing, and resolved attribution is not implemented.</p>
      <aside className="pr-warning" aria-label="Static-analysis limitations"><strong>Limited rule-based coverage</strong>
        <p>The local rules detect selected patterns, not every defect or supported language feature. Original scanner severity and normalized application severity use different scales.</p>
        {result.warnings.length > 0 && <ul>{result.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}
      </aside>
    </article>
    <div className="panel saved-review-section">
      <Findings items={result.findings} side="head" available />
      <Findings items={result.baseline_findings} side="baseline" available={result.baseline_status === 'available'} />
    </div>
    <section className="panel saved-review-section" aria-labelledby="static-files-title">
      <h3 id="static-files-title">File coverage</h3>
      <p className="input-help">Each revision has its own file records. Expected absence (for additions or deletions) differs from skipped files and analysis errors. Omitted filenames may not be available.</p>
      {(['head', 'baseline'] as const).map(side => {
        const files = result.files.filter(f => f.revision_side === side)
        return <section key={side} aria-labelledby={`static-${side}-files`}>
          <h4 id={`static-${side}-files`}>{side === 'head' ? 'Head' : 'Baseline'} files</h4>
          <p>{files.filter(f => f.status === 'analyzed').length} analyzed · {files.filter(f => f.status === 'skipped').length} skipped · {files.filter(f => f.status === 'error').length} errors · {files.filter(f => f.status === 'not_present').length} not present</p>
          {files.length === 0 && <p>No file coverage records returned for this revision.</p>}
          <ul className="pr-files">{files.map((file, i) => <li key={`${file.file_path}:${i}`}>
            <div className="pr-file-heading"><code>{file.file_path}</code><span className="status-tag">{file.status.replace('_', ' ')}</span></div>
            <p className="input-help">{file.language ?? 'Language not provided'} · {file.change_status}</p>
            {file.previous_path && <p className="input-help">Previous path: <code>{file.previous_path}</code></p>}
            {file.status !== 'analyzed' && <p>{file.reason ?? 'No reason provided.'}</p>}
          </li>)}</ul>
        </section>
      })}
    </section>
  </section>
}
