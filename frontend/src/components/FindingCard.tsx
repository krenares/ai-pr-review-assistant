import type { ReactNode } from 'react'
import { SeverityBadge, severityOrder } from './ReviewStatus'
export default function FindingCard({ severity, title, path, location, category, explanation, fix, children }: {
  severity: string | null; title: string; path: string; location: ReactNode; category?: string; explanation: string; fix?: string; children?: ReactNode
}) {
  const tone = severityOrder.includes(severity as typeof severityOrder[number]) ? severity!.toLowerCase() : 'unknown'
  return <li className={`finding-card finding-card--${tone}`}><details><summary><span className="finding-title"><SeverityBadge severity={severity} /><strong>{title}</strong></span><span className="finding-context"><code>{path}</code><span>{location}</span>{category && <span className="finding-category">{category}</span>}</span></summary>
    <div className="finding-body"><h4>Why it matters</h4><p>{explanation}</p>{fix && <><h4>Recommended fix</h4><p>{fix}</p></>}{children}</div>
  </details></li>
}
