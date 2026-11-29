import ReviewStatus, { sortBySeverity } from './ReviewStatus'
import FindingCard from './FindingCard'
import type { EvidenceCoverage } from './ReviewStatus'
import { Link } from 'react-router'
import type { ReactNode } from 'react'
import type { StaticDisplayResult, StaticDisplayFinding, RevisionSide } from '../api/staticAnalysis'
import ReviewTimestamp from './ReviewTimestamp'

const fileTone = { analyzed: 'status-tag--success', skipped: 'status-tag--warning', error: 'status-tag--danger', not_present: '' } as Record<string, string>

function Findings({ items, side, available, children }: { items: StaticDisplayFinding[]; side: RevisionSide; available: boolean; children: ReactNode }) {
  return <section className="findings-group" aria-labelledby={`static-${side}-findings`}>
    <h4 id={`static-${side}-findings`}>{side === 'head' ? 'Head' : 'Baseline'} findings ({available ? items.length : 'unassessed'})</h4>
    {children}
    {!available ? <p className="muted">{side === 'baseline' ? 'Baseline unavailable. No baseline findings could be assessed.' : 'Head analysis unavailable. Findings are unassessed.'}</p>
      : items.length === 0 && <p className="input-help">No rule findings returned for this scope. This does not establish that the code is defect-free; check coverage and warnings.</p>}
    <ul className="analysis-findings">{sortBySeverity(items).map((item, i) => <FindingCard key={`${item.rule_id}:${item.file_path}:${item.start_line}:${i}`} severity={item.severity} title={item.rule_id} path={item.file_path} location={`Line ${item.start_line}, column ${item.start_column} → line ${item.end_line}, column ${item.end_column}`} explanation={item.message}>
      <p className="finding-meta"><span>Original scanner severity: {item.original_severity ?? 'Not provided'}</span><span>Normalized: {item.severity ?? 'Not provided'}</span>
        <span>{item.coverage_status === 'complete_file' ? 'Complete source file' : 'Parser or rule errors — incomplete analysis'}</span>
        <span>Revision: <code>{item.analysis_revision}</code></span></p>
      <p className="input-help">Change attribution not assessed. Rule findings require manual review.</p>
    </FindingCard>)}</ul>
  </section>
}

export default function StaticAnalysisResults({ result, showSavedLink = true }: { result: StaticDisplayResult; showSavedLink?: boolean }) {
  const total = result.findings.length + result.baseline_findings.length
  const coverage = (side: RevisionSide): EvidenceCoverage => {
    const files = result.files.filter(f => f.revision_side === side)
    const findings = side === 'head' ? result.findings : result.baseline_findings
    const revision = side === 'head' ? result.head_sha : result.baseline_sha
    if (result.status !== 'completed' || result.files_not_retrieved > 0 || files.some(f => f.status === 'error' || f.status === 'skipped') || findings.some(f => f.coverage_status !== 'complete_file')) return 'partial'
    if (new Set(files.map(f => f.file_path)).size !== result.changed_files || files.some(f => f.status === 'analyzed' && (!revision || f.analysis_revision !== revision)) || !files.some(f => f.status === 'analyzed') || result.warnings.length > 0 || side === 'baseline' && result.baseline_status !== 'available') return 'unknown'
    return 'complete'
  }
  return <section className="static-results" aria-labelledby="static-results-title">
    <article className="panel">
      <div className="card-heading"><div><h3 id="static-results-title">{result.repository} #{result.pr_number}</h3>
        <p className="muted card-subtitle">{result.engine} {result.engine_version} · {result.completed_at ? <ReviewTimestamp value={result.completed_at} /> : 'Completion time unavailable'}</p></div>
        <div className="card-heading-actions"><span className={`status-tag review-status${result.status === 'completed' ? ' status-tag--success' : ' status-tag--warning'}`}>{result.status}</span>
          {showSavedLink && <Link className="button-secondary" to={`/static-analysis/history/${result.scan_id}`}>Open saved scan</Link>}</div></div>
      <dl className="stat-row"><div><dt>Head findings</dt><dd>{result.status === 'unavailable' ? 'Unknown' : result.findings.length}</dd></div><div><dt>Baseline findings</dt><dd>{result.baseline_status === 'available' ? result.baseline_findings.length : 'Unknown'}</dd></div><div><dt>Changed files</dt><dd>{result.changed_files}</dd></div><div><dt>Duration</dt><dd>{result.duration_ms === null ? 'Unknown' : `${(result.duration_ms / 1000).toFixed(2)}s`}</dd></div></dl>
      {result.status !== 'completed' && <aside className="notice notice--warning"><strong>{result.status === 'partial' ? 'Partial static analysis' : 'Complete head analysis unavailable'}</strong>
        <p>Review per-file coverage and warnings before interpreting findings.</p></aside>}
      <details className="disclosure"><summary>Scan metadata & revisions</summary><dl className="settings-list">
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
      </dl></details>
      <details className="disclosure" aria-label="Static-analysis limitations"><summary>Limited rule-based coverage{result.warnings.length > 0 && ` · ${result.warnings.length} warnings`}</summary><p>{result.disclaimer}</p>
        <p>The local rules detect selected patterns, not every defect or supported language feature. Original scanner severity and normalized application severity use different scales.</p>
        <p>Head and baseline reports may describe the same issue. This total is not a unique-defect count. Findings are not automatically classified as new or pre-existing.</p>
        {result.warnings.length > 0 && <ul>{result.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}
      </details>
    </article>
    <div className="panel saved-review-section">
      <Findings items={result.findings} side="head" available={result.status !== 'unavailable'}>
        <ReviewStatus severities={result.findings.map(f => f.severity)} coverage={coverage('head')} completed={result.status !== 'unavailable'} scope="Semgrep · Head" />
      </Findings>
      <Findings items={result.baseline_findings} side="baseline" available={result.baseline_status === 'available'}>
        <ReviewStatus severities={result.baseline_findings.map(f => f.severity)} coverage={coverage('baseline')} completed={result.baseline_status === 'available'} scope="Semgrep · Baseline" />
      </Findings>
    </div>
    <section className="panel saved-review-section" aria-labelledby="static-files-title">
      <div className="section-heading"><h3 id="static-files-title">File coverage</h3><span className="muted">Per revision · skipped and unavailable files are not analyzed</span></div>
      <div className="coverage-columns">{(['head', 'baseline'] as const).map(side => {
        const files = result.files.filter(f => f.revision_side === side)
        return <section key={side} aria-labelledby={`static-${side}-files`}>
          <h4 id={`static-${side}-files`}>{side === 'head' ? 'Head' : 'Baseline'} files</h4>
          <p className="muted">{files.filter(f => f.status === 'analyzed').length} analyzed · {files.filter(f => f.status === 'skipped').length} skipped · {files.filter(f => f.status === 'error').length} errors · {files.filter(f => f.status === 'not_present').length} not present</p>
          {files.length === 0 && <p>No file coverage records returned for this revision.</p>}
          <ul className="pr-files">{files.map((file, i) => <li key={`${file.file_path}:${i}`}>
            <div className="pr-file-heading"><code>{file.file_path}</code><span className={`status-tag review-status ${fileTone[file.status] ?? ''}`}>{file.status.replace('_', ' ')}</span></div>
            <p className="input-help">{file.language ?? 'Language not provided'} · {file.change_status}</p>
            {file.previous_path && <p className="input-help">Previous path: <code>{file.previous_path}</code></p>}
            {file.status !== 'analyzed' && <p>{file.reason ?? 'No reason provided.'}</p>}
          </li>)}</ul>
        </section>
      })}</div>
    </section>
  </section>
}
