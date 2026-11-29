import QualityMetrics from './QualityMetrics'
import { Link } from 'react-router'
import type { QualityAssessment } from '../api/qualityAssessment'
import { staticScanDisplay } from '../api/staticHistory'
import ComparisonResults from './ComparisonResults'
import StaticAnalysisResults from './StaticAnalysisResults'

export default function QualityAssessmentResults({ data }: { data: QualityAssessment }) {
  return <section className="results-section" aria-labelledby="quality-result-title">
    <div className="section-heading"><h3 id="quality-result-title">{data.repository} #{data.pr_number}</h3></div>
    {data.status === 'empty' && <div className="panel" role="status"><h4>No completed saved analyses</h4>
      <p className="muted">No saved AI reviews or static scan for this PR. Start a review or scan to add evidence.</p></div>}
    <aside className="notice notice--info" aria-label="Assessment scope"><strong>Revision alignment is unknown.</strong>
      <details><summary>Selection and coverage limitations</summary><p>Historical AI review revisions were not stored. A static scan's known revision does not establish matching AI coverage.</p><ul>{data.limitations.map((text, i) => <li key={i}>{text}</li>)}</ul>
        <p>{data.disclaimer} Similar findings or severity labels do not establish agreement or accuracy. No combined unique-defect count is calculated.</p><p>Historical AI token breakdowns, costs and PR churn totals remain unavailable; a static snapshot may retain its changed-file total.</p></details>
    </aside>
    {data.quality_metrics ? <QualityMetrics data={data.quality_metrics} /> : <p className="input-help">Quality metrics are unavailable from this saved-response version.</p>}
    <ComparisonResults data={data.ai} compact />
    <section className="results-section" aria-labelledby="quality-static-title">
      <div className="section-heading"><h3 id="quality-static-title">Saved static analysis</h3></div>
      {data.static_analysis.status === 'available' ? <StaticAnalysisResults result={staticScanDisplay(data.static_analysis.scan)} />
        : <div className="panel"><span className="status-tag">No completed saved static scan</span>
          <p className="muted">A saved zero-findings scan would still appear here. Partial or unavailable runs are not selected.</p>
          <Link className="text-link" to="/static-analysis/history">Open Scan History</Link></div>}
    </section>
  </section>
}
