import Icon from './Icon'
import type { QualityMetrics as Metrics } from '../api/qualityMetrics'
export default function QualityMetrics({ data }: { data: Metrics }) {
  const metric = (n: number | null) => n === null ? 'Not stored' : n.toLocaleString()
  return <section className="panel saved-review-section" aria-labelledby="quality-metrics-title">
    <h3 id="quality-metrics-title">Change metrics & review context</h3>
    <div className="review-signal review-signal--neutral" aria-label="Combined evidence status"><div className="signal-heading"><span className="signal-icon"><Icon name="info" /></span><div><span className="signal-scope">Combined evidence</span><h3>Incomplete / Unknown</h3></div></div>
      <p>Compare source findings below. Historical AI revisions cannot be aligned with the static scan.</p><div className="evidence-chips"><span>AI reviews {data.sources.filter(s => s.revision_side === 'ai_unknown' && s.status === 'available').length}/3</span><span>Head scan {data.sources.some(s => s.source === 'Semgrep' && s.revision_side === 'head' && s.status === 'available') ? 'available' : 'missing'}</span><span>Revision alignment unknown</span></div>
    </div>
    <dl className="comparison-metrics">
      <div><dt>Changed files</dt><dd>{metric(data.change.changed_files)}</dd></div>
      <div><dt>Added lines</dt><dd>{metric(data.change.additions)}</dd></div>
      <div><dt>Removed lines</dt><dd>{metric(data.change.deletions)}</dd></div>
      <div><dt>Changed lines (added + removed)</dt><dd>{metric(data.change.changed_lines)}</dd></div>
    </dl>
    <details className="analysis-coverage"><summary>Metric sources & review-priority method</summary><p className="input-help">{data.change.note}</p>
    {data.change.revision && <p className="input-help">Static snapshot revision: <code>{data.change.revision}</code></p>}
    <p><strong>Reported-severity review priority: {data.review_priority === 'unknown' ? 'Unknown — insufficient coverage or missing results' : data.review_priority === 'no_reported_findings' ? 'No reported findings in the available scope' : data.review_priority}</strong></p>
    <p className="input-help">{data.methodology}</p></details>
    {data.missing_sources.length > 0 && <p className="pr-warning">Missing sources: {data.missing_sources.join(', ')}. Missing is not zero findings.</p>}
    {data.limited_sources.length > 0 && <p className="pr-warning">Incomplete or unknown coverage: {data.limited_sources.join(', ')}.</p>}
    <details><summary>Finding report breakdowns by source and revision</summary>
      <p className="input-help">Counts include duplicate reports within each source. Sources are not added into a unique-defect total. Semgrep categories are not stored and are not inferred.</p>
      {data.sources.map(s => <section key={`${s.source}-${s.revision_side}`}>
        <h4>{s.source} {s.revision_side === 'ai_unknown' ? '(AI revision unknown)' : s.revision_side}</h4>
        <p>{s.status === 'missing' ? 'No saved result — findings unknown' : `${s.finding_reports} finding reports · ${s.coverage.replaceAll('_', ' ')}`}</p>
        {s.by_severity && <p>{s.source === 'Semgrep' ? 'Normalized severity' : 'Reported severity'}: {Object.entries(s.by_severity).map(([k,v]) => `${k}: ${v}`).join(' · ')}</p>}
        {s.by_category && <p>Category: {Object.entries(s.by_category).map(([k,v]) => `${k}: ${v}`).join(' · ')}</p>}
      </section>)}
    </details>
  </section>
}
