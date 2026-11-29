import Icon from './Icon'
export type EvidenceCoverage = 'complete' | 'partial' | 'unknown'
export const severityOrder = ['Critical', 'High', 'Medium', 'Low'] as const
const severityRank = (severity: string | null) => {
  const index = severityOrder.indexOf(severity as typeof severityOrder[number])
  return index === -1 ? severityOrder.length : index
}
/** Display-only ordering: most severe first, original order preserved within a severity. */
export function sortBySeverity<T extends { severity: string | null }>(items: T[]): T[] {
  return items.map((item, index) => ({ item, index }))
    .sort((a, b) => severityRank(a.item.severity) - severityRank(b.item.severity) || a.index - b.index)
    .map(entry => entry.item)
}
export function reviewStatus(severities: (string | null)[], coverage: EvidenceCoverage, completed = true) {
  if (!completed || coverage !== 'complete' || severities.some(s => !severityOrder.includes(s as typeof severityOrder[number])))
    return { tone: 'neutral', label: 'Incomplete / Unknown', icon: 'info' as const, action: 'Check coverage and available findings before deciding next steps.' }
  if (severities.some(s => s === 'Critical' || s === 'High')) return { tone: 'danger', label: 'Action needed', icon: 'alert' as const, action: 'Investigate high-priority findings and verify the recommended fixes.' }
  if (severities.includes('Medium')) return { tone: 'warning', label: 'Review advised', icon: 'alert' as const, action: 'Review the findings and confirm their impact.' }
  if (severities.length) return { tone: 'low', label: 'Minor findings', icon: 'info' as const, action: 'Consider the suggested improvements.' }
  return { tone: 'success', label: 'No issues found', icon: 'check' as const, action: 'No findings in the analyzed scope. This is not a merge approval.' }
}
export function SeverityBadge({ severity }: { severity: string | null }) {
  const known = severityOrder.includes(severity as typeof severityOrder[number])
  return <span className={`severity severity--${known ? severity!.toLowerCase() : 'unknown'}`}><span className="severity-mark" aria-hidden="true">{severity === 'Critical' || severity === 'High' ? '!' : '•'}</span> {severity ?? 'Unknown'}</span>
}
export default function ReviewStatus({ severities, coverage, completed = true, scope = 'Analysis' }: {
  severities: (string | null)[]; coverage: EvidenceCoverage; completed?: boolean; scope?: string
}) {
  const status = reviewStatus(severities, coverage, completed)
  const unknown = severities.filter(s => !severityOrder.includes(s as typeof severityOrder[number])).length
  const count = (value: number) => <strong className={value === 0 ? 'is-zero' : undefined}>{value}</strong>
  return <section className={`review-signal review-signal--${status.tone}`} aria-label={`${scope} review status`}>
    <div className="signal-heading"><span className="signal-icon"><Icon name={status.icon} /></span><div><span className="signal-scope">{scope}</span><h3>{status.label}</h3></div><span className="signal-count">{completed ? `${severities.length} ${coverage === 'complete' ? '' : 'reported '}${severities.length === 1 ? 'finding' : 'findings'}` : 'Unassessed'}</span></div>
    <p>{status.action}</p>
    {completed && severities.length > 0 && <div className="severity-distribution" aria-label="Severity distribution">{severityOrder.map(s => <span key={s}><SeverityBadge severity={s} />{count(severities.filter(v => v === s).length)}</span>)}{unknown > 0 && <span><SeverityBadge severity={null} />{count(unknown)}</span>}</div>}
    {coverage !== 'complete' && <span className="signal-note">{coverage === 'partial' ? 'Partial coverage' : 'Coverage not fully known'}{severities.length === 0 ? ' · zero findings is not complete evidence.' : ''}</span>}
  </section>
}
