import { isQualityMetrics } from './qualityMetrics'
import type { QualityMetrics } from './qualityMetrics'
import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { comparisonQuery, isComparisonResponse } from './comparison'
import type { ComparisonResponse } from './comparison'
import { isStoredStaticRun } from './staticHistory'
import type { StoredStaticRun } from './staticHistory'

export interface QualityAssessment {
  repository: string
  pr_number: number
  status: 'available' | 'empty'
  ai: ComparisonResponse
  static_analysis: { selection: 'latest_completed' } & (
    { status: 'available'; scan: StoredStaticRun } | { status: 'missing'; scan: null }
  )
  revision_alignment: 'unknown'
  historical_ai_revision: null
  quality_metrics?: QualityMetrics | null
  limitations: string[]
  disclaimer: string
}
export class QualityAssessmentError extends Error {}
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

function valid(v: unknown, repository: string, number: number): v is QualityAssessment {
  if (!record(v) || v.repository !== repository || v.pr_number !== number || !isComparisonResponse(v.ai)
    || v.ai.repository !== repository || v.ai.pr_number !== number || !record(v.static_analysis)) return false
  const scan = v.static_analysis
  const staticValid = scan.status === 'missing' ? scan.scan === null
    : scan.status === 'available' && isStoredStaticRun(scan.scan) && scan.scan.status === 'completed'
      && `${scan.scan.repository_owner}/${scan.scan.repository_name}`.toLowerCase() === repository && scan.scan.pr_number === number
  return staticValid && scan.selection === 'latest_completed'
    && v.status === (v.ai.available_providers.length > 0 || scan.status === 'available' ? 'available' : 'empty')
    && (v.quality_metrics === undefined || v.quality_metrics === null || isQualityMetrics(v.quality_metrics))
    && v.revision_alignment === 'unknown' && v.historical_ai_revision === null
    && Array.isArray(v.limitations) && v.limitations.every(text => typeof text === 'string') && typeof v.disclaimer === 'string'
}

export async function fetchQualityAssessment(repository: string, prNumber: string, signal: AbortSignal): Promise<QualityAssessment> {
  const query = comparisonQuery(repository, prNumber)
  try {
    const params = new URLSearchParams({ repository: query.repository, pr_number: String(query.pr_number) })
    const response = await apiFetch(`${apiBaseUrl}/api/quality-assessment?${params}`, {
      method: 'GET', headers: { Accept: 'application/json' }, redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
    })
    if (!response.ok) throw new QualityAssessmentError('Saved quality assessment is unavailable. Check FastAPI and PostgreSQL, then try again.')
    const value: unknown = await response.json()
    if (!valid(value, query.repository, query.pr_number)) throw new QualityAssessmentError('The backend returned an unexpected quality assessment response.')
    return value
  } catch (error) {
    if (error instanceof QualityAssessmentError) throw error
    throw new QualityAssessmentError('Could not load the saved assessment. The request failed or timed out. Please try again.')
  }
}
