import type { QualityMetrics as Metrics } from '../api/qualityMetrics'
export default function QualityMetrics({ data }: { data: Metrics }) {
  const metric = (n: number | null) => n === null ? 'Not stored' : n.toLocaleString()
  const aiAvailable = data.sources.filter(s => s.revision_side === 'ai_unknown' && s.status === 'available').length
  const headScan = data.sources.some(s => s.source === 'Semgrep' && s.revision_side === 'head' && s.status === 'available')
  return <section className="panel saved-review-section" aria-labelledby="quality-metrics-title">
    <div className="section-heading"><h3 id="quality-metrics-title">Change metrics & sources</h3>
      <span className="status-tag">Combined evidence: Incomplete / Unknown</span></div>
    <div className="evidence-chips">
      <span className={aiAvailable === 3 ? 'chip--success' : aiAvailable ? 'chip--warning' : 'chip--muted'}>AI reviews {aiAvailable}/3</span>
      <span className={headScan ? 'chip--success' : 'chip--muted'}>Head scan {headScan ? 'available' : 'missing'}</span>
      <span className="chip--muted">Revision alignment unknown</span>
    </div>
    <dl className="stat-row">
      <div><dt>Changed files</dt><dd>{metric(data.change.changed_files)}</dd></div>
      <div><dt>Added lines</dt><dd className={data.change.additions === null ? undefined : 'pr-additions'}>{metric(data.change.additions)}</dd></div>
      <div><dt>Removed lines</dt><dd className={data.change.deletions === null ? undefined : 'pr-deletions'}>{metric(data.change.deletions)}</dd></div>
      <div><dt>Changed lines (added + removed)</dt><dd>{metric(data.change.changed_lines)}</dd></div>
    </dl>
    {data.missing_sources.length > 0 && <p className="notice notice--warning">Missing sources: {data.missing_sources.join(', ')}. Missing is not zero findings.</p>}
    {data.limited_sources.length > 0 && <p className="notice notice--warning">Incomplete or unknown coverage: {data.limited_sources.join(', ')}.</p>}
    <details className="disclosure"><summary>Finding report breakdowns by source and revision</summary>
      <p className="input-help">Counts include duplicate reports within each source. Sources are not added into a unique-defect total. Semgrep categories are not stored and are not inferred.</p>
      <div className="source-breakdown">{data.sources.map(s => <section key={`${s.source}-${s.revision_side}`}>
        <h4>{s.source} {s.revision_side === 'ai_unknown' ? '(AI revision unknown)' : s.revision_side}</h4>
        <p>{s.status === 'missing' ? 'No saved result — findings unknown' : `${s.finding_reports} finding reports · ${s.coverage.replaceAll('_', ' ')}`}</p>
        {s.by_severity && <p className="muted">{s.source === 'Semgrep' ? 'Normalized severity' : 'Reported severity'}: {Object.entries(s.by_severity).map(([k,v]) => `${k}: ${v}`).join(' · ')}</p>}
        {s.by_category && <p className="muted">Category: {Object.entries(s.by_category).map(([k,v]) => `${k}: ${v}`).join(' · ')}</p>}
      </section>)}</div>
    </details>
    <details className="disclosure"><summary>Metric sources & review-priority method</summary><p className="input-help">{data.change.note}</p>
      {data.change.revision && <p className="input-help">Static snapshot revision: <code>{data.change.revision}</code></p>}
      <p><strong>Reported-severity review priority: {data.review_priority === 'unknown' ? 'Unknown — insufficient coverage or missing results' : data.review_priority === 'no_reported_findings' ? 'No reported findings in the available scope' : data.review_priority}</strong></p>
      <p className="input-help">{data.methodology}</p></details>
  </section>
}
