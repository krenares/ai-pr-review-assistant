import QualityMetrics from './QualityMetrics'
import { Link } from 'react-router'
import type { QualityAssessment } from '../api/qualityAssessment'
import { staticScanDisplay } from '../api/staticHistory'
import ComparisonResults from './ComparisonResults'
import StaticAnalysisResults from './StaticAnalysisResults'

export default function QualityAssessmentResults({ data }: { data: QualityAssessment }) {
  return <section aria-labelledby="quality-result-title">
    <h3 id="quality-result-title">{data.repository} #{data.pr_number}</h3>
    {data.status === 'empty' && <div className="panel" role="status"><h4>No completed saved analyses</h4>
      <p>No completed AI reviews or static scan are saved for this repository and PR. Reading this report never starts an analysis.</p></div>}
    <aside className="analysis-disclaimer" aria-label="Assessment scope">
      <strong>Revision alignment is unknown.</strong> Historical AI review revisions were not stored. A static scan's known revision does not establish matching AI coverage.
      <details><summary>Selection and coverage limitations</summary><ul>{data.limitations.map((text, i) => <li key={i}>{text}</li>)}</ul>
        <p>Historical AI token breakdowns, costs and PR churn totals remain unavailable; a static snapshot may retain its changed-file total.</p></details>
    </aside>
    <p className="input-help">{data.disclaimer} Similar findings or severity labels do not establish agreement or accuracy. No combined unique-defect count is calculated.</p>
    {data.quality_metrics ? <QualityMetrics data={data.quality_metrics} /> : <p className="input-help">Quality metrics are unavailable from this saved-response version.</p>}
    <ComparisonResults data={data.ai} compact />
    <section className="saved-review-section" aria-labelledby="quality-static-title"><h3 id="quality-static-title">Saved static analysis</h3>
      {data.static_analysis.status === 'available' ? <StaticAnalysisResults result={staticScanDisplay(data.static_analysis.scan)} />
        : <div className="panel"><span className="status-tag">No completed saved static scan</span>
          <p>A saved zero-findings scan would still appear here. Partial or unavailable runs are not selected.</p>
          <Link className="text-link" to="/static-analysis/history">Open Scan History</Link></div>}
    </section>
  </section>
}
