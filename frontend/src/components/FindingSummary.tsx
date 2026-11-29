import ReviewStatus from './ReviewStatus'
import type { EvidenceCoverage } from './ReviewStatus'
export default function FindingSummary({ findings, partial, coverage = 'unknown', completed = true }: {
  findings: { severity: string; category: string }[]; partial: boolean; coverage?: EvidenceCoverage; completed?: boolean
}) {
  const count = (field: 'severity' | 'category', keys: string[]) => keys.map(k => `${k}: ${findings.filter(f => f[field] === k).length}`).join(' · ')
  return <><ReviewStatus severities={findings.map(f => f.severity)} coverage={partial ? 'partial' : coverage} completed={completed} scope="AI review" />
    <details className="analysis-coverage"><summary>Finding report breakdown ({findings.length})</summary>
      <p>Severity: {count('severity', ['Critical','High','Medium','Low'])}</p><p>Category: {count('category', ['Bug','Security','Performance','Maintainability'])}</p>
      <p className="input-help">Reports include duplicates; these are not unique defects or a quality score. {partial ? 'Coverage is incomplete.' : 'Only the reported analysis scope was reviewed.'} Zero reports do not establish safety.</p>
    </details></>
}
