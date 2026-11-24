export interface ChangeMetrics {
  source: 'github_pr_metadata' | 'saved_static_snapshot' | 'not_stored'
  revision: string | null
  changed_files: number | null
  additions: number | null
  deletions: number | null
  changed_lines: number | null
  patch_coverage: 'complete' | 'incomplete' | 'unknown'
  note: string
}
export interface SourceMetrics {
  source: string
  record_id: string | null
  revision_side: 'ai_unknown' | 'head' | 'baseline'
  status: 'available' | 'missing'
  finding_reports: number | null
  by_severity: Record<string, number> | null
  by_category: Record<string, number> | null
  coverage: 'reported_scope' | 'incomplete' | 'unknown' | 'missing'
}
export interface QualityMetrics {
  policy: 'reported-severity-v1'
  change: ChangeMetrics
  sources: SourceMetrics[]
  review_priority: 'Critical' | 'High' | 'Medium' | 'Low' | 'no_reported_findings' | 'unknown'
  missing_sources: string[]
  limited_sources: string[]
  revision_alignment: 'unknown'
  methodology: string
}
const record = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)
const count = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const nullableCount = (v: unknown) => v === null || count(v)
const strings = (v: unknown): v is string[] => Array.isArray(v) && v.every(x => typeof x === 'string')
const counts = (v: unknown) => record(v) && Object.values(v).every(count)
export function isChangeMetrics(v: unknown): v is ChangeMetrics {
  return record(v) && ['github_pr_metadata','saved_static_snapshot','not_stored'].includes(v.source as string)
    && (v.revision === null || typeof v.revision === 'string')
    && ['changed_files','additions','deletions','changed_lines'].every(k => nullableCount(v[k]))
    && ['complete','incomplete','unknown'].includes(v.patch_coverage as string) && typeof v.note === 'string'
    && (v.changed_lines === null ? v.additions === null || v.deletions === null
      : count(v.additions) && count(v.deletions) && v.changed_lines === v.additions + v.deletions)
}
export function isQualityMetrics(v: unknown): v is QualityMetrics {
  return record(v) && v.policy === 'reported-severity-v1' && isChangeMetrics(v.change)
    && ['Critical','High','Medium','Low','no_reported_findings','unknown'].includes(v.review_priority as string)
    && strings(v.missing_sources) && strings(v.limited_sources) && v.revision_alignment === 'unknown'
    && typeof v.methodology === 'string' && Array.isArray(v.sources) && v.sources.length === 5
    && v.sources.every((s, i) => record(s) && s.source === ['OpenAI','Anthropic','Gemini','Semgrep','Semgrep'][i]
      && s.revision_side === ['ai_unknown','ai_unknown','ai_unknown','head','baseline'][i]
      && (s.record_id === null || typeof s.record_id === 'string')
      && ['reported_scope','incomplete','unknown','missing'].includes(s.coverage as string)
      && (s.status === 'missing' ? s.finding_reports === null && s.by_severity === null && s.by_category === null && s.coverage === 'missing'
        : s.status === 'available' && count(s.finding_reports) && counts(s.by_severity)
          && Object.values(s.by_severity as Record<string, number>).reduce((a,b) => a+b,0) === s.finding_reports
          && (i >= 3 ? s.by_category === null : counts(s.by_category)
            && Object.values(s.by_category as Record<string,number>).reduce((a,b) => a+b,0) === s.finding_reports)))
}
