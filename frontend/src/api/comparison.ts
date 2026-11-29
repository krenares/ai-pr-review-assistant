import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { isFile, isFinding, savedReviewPath } from './reviewHistory'
import type { StoredFile, StoredFinding } from './reviewHistory'

export const providers = ['OpenAI', 'Anthropic', 'Gemini'] as const
export type ComparisonProvider = typeof providers[number]
export const providerNames: Record<ComparisonProvider, string> = {
  OpenAI: 'OpenAI', Anthropic: 'Claude (Anthropic)', Gemini: 'Google Gemini',
}
export const severities = ['Critical', 'High', 'Medium', 'Low'] as const
export interface ComparisonReview {
  review_id: string
  created_at: string
  model_identifier: string
  requested_model_identifier?: string | null
  stored_provider: ComparisonProvider | 'Claude'
  status: 'completed'
  summary: string | null
  finding_count: number
  finding_counts_by_severity: Record<typeof severities[number], number>
  findings: StoredFinding[]
  usage: {
    input_tokens: number | null; output_tokens: number | null; total_tokens: number | null
    total_tokens_source: 'derived_from_stored_input_output' | 'unavailable'
    thinking_tokens: null; thinking_tokens_status: 'not_stored'
  }
  estimated_cost_usd: null
  cost_status: 'not_stored'
  coverage: {
    files_analyzed: number; diff_characters_analyzed: number; is_partial: boolean
    file_details_status: 'available' | 'not_recorded'; reviewed_files: StoredFile[]
    analyzed_files: string[] | null; skipped_files: StoredFile[] | null
    total_pr_files: null; files_not_retrieved: null; coverage_percentage: null
  }
}
export type ProviderComparison = { provider: ComparisonProvider } & (
  { status: 'available'; review: ComparisonReview } | { status: 'missing'; review: null }
)
export interface ComparisonResponse {
  repository: string; pr_number: number; selection: 'latest_completed_per_provider'
  available_providers: ComparisonProvider[]; missing_providers: ComparisonProvider[]
  providers: ProviderComparison[]; limitations: string[]; disclaimer: string
}
export class ComparisonError extends Error {
  constructor(message: string, readonly status: number | null = null) { super(message) }
}
export function comparisonQuery(repository: string, prNumber: string) {
  const normalized = repository.trim().toLowerCase()
  const match = /^([a-z0-9-]{1,100})\/([a-z0-9_.-]{1,100})$/.exec(normalized)
  if (!match || ['.', '..'].includes(match[2])) throw new ComparisonError('Enter a repository as owner/repo.')
  const normalizedNumber = prNumber.trim()
  const parsedNumber = Number(normalizedNumber)
  if (!/^[1-9][0-9]*$/.test(normalizedNumber) || !Number.isSafeInteger(parsedNumber) || parsedNumber > 2147483647) {
    throw new ComparisonError('Enter a positive whole PR number up to 2147483647.')
  }
  return { repository: normalized, pr_number: parsedNumber }
}
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const count = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const optionalCount = (v: unknown) => v === null || count(v)
function isReview(v: unknown): v is ComparisonReview {
  if (!record(v) || !record(v.usage) || !record(v.coverage) || !record(v.finding_counts_by_severity)) return false
  const u = v.usage, c = v.coverage
  return typeof v.review_id === 'string' && savedReviewPath(`/api/reviews/${v.review_id}`) !== null
    && typeof v.created_at === 'string' && Number.isFinite(Date.parse(v.created_at))
    && (v.requested_model_identifier === undefined || v.requested_model_identifier === null || typeof v.requested_model_identifier === 'string')
    && typeof v.model_identifier === 'string' && ['OpenAI', 'Anthropic', 'Claude', 'Gemini'].includes(v.stored_provider as string)
    && v.status === 'completed' && (v.summary === null || typeof v.summary === 'string')
    && count(v.finding_count) && Array.isArray(v.findings) && v.findings.every(isFinding) && v.finding_count === v.findings.length
    && severities.every(s => count((v.finding_counts_by_severity as Record<string, unknown>)[s])
      && (v.finding_counts_by_severity as Record<string, unknown>)[s] === (v.findings as StoredFinding[]).filter(f => f.severity === s).length)
    && optionalCount(u.input_tokens) && optionalCount(u.output_tokens) && optionalCount(u.total_tokens)
    && (u.total_tokens_source === 'unavailable' ? u.total_tokens === null
      : u.total_tokens_source === 'derived_from_stored_input_output' && count(u.input_tokens) && count(u.output_tokens) && u.total_tokens === u.input_tokens + u.output_tokens)
    && u.thinking_tokens === null && u.thinking_tokens_status === 'not_stored'
    && v.estimated_cost_usd === null && v.cost_status === 'not_stored'
    && count(c.files_analyzed) && count(c.diff_characters_analyzed) && typeof c.is_partial === 'boolean'
    && ['available', 'not_recorded'].includes(c.file_details_status as string)
    && Array.isArray(c.reviewed_files) && c.reviewed_files.every(isFile)
    && (c.analyzed_files === null || Array.isArray(c.analyzed_files) && c.analyzed_files.every(p => typeof p === 'string'))
    && (c.skipped_files === null || Array.isArray(c.skipped_files) && c.skipped_files.every(isFile))
    && c.total_pr_files === null && c.files_not_retrieved === null && c.coverage_percentage === null
}
export function isComparisonResponse(v: unknown): v is ComparisonResponse {
  if (!record(v) || !Array.isArray(v.providers) || v.providers.length !== 3) return false
  return v.selection === 'latest_completed_per_provider' && typeof v.repository === 'string' && count(v.pr_number)
    && v.providers.every((slot, i) => record(slot) && slot.provider === providers[i]
      && (slot.status === 'missing' ? slot.review === null : slot.status === 'available' && isReview(slot.review)
        && (slot.review.stored_provider === slot.provider || slot.provider === 'Anthropic' && slot.review.stored_provider === 'Claude')))
    && JSON.stringify(v.available_providers) === JSON.stringify(v.providers.filter(s => s.status === 'available').map(s => s.provider))
    && JSON.stringify(v.missing_providers) === JSON.stringify(v.providers.filter(s => s.status === 'missing').map(s => s.provider))
    && Array.isArray(v.limitations) && v.limitations.every(s => typeof s === 'string') && typeof v.disclaimer === 'string'
}
export async function fetchComparison(repository: string, number: string, signal: AbortSignal): Promise<ComparisonResponse> {
  const query = comparisonQuery(repository, number)
  try {
    const params = new URLSearchParams({ repository: query.repository, pr_number: String(query.pr_number) })
    const response = await apiFetch(`${apiBaseUrl}/api/reviews/comparison?${params}`, {
      method: 'GET', headers: { Accept: 'application/json' }, redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
    })
    if (!response.ok) throw new ComparisonError(response.status === 404
      ? 'No completed saved reviews were found for this pull request.'
      : 'Comparison is unavailable. Check that FastAPI and PostgreSQL are running, then try again.', response.status)
    const value: unknown = await response.json()
    if (!isComparisonResponse(value) || value.repository !== query.repository || value.pr_number !== query.pr_number) {
      throw new ComparisonError('The backend returned an unexpected comparison response.')
    }
    return value
  } catch (error) {
    if (error instanceof ComparisonError) throw error
    throw new ComparisonError('Could not load comparison. The request failed or timed out. Please try again.')
  }
}
