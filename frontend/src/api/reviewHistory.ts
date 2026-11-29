import { apiBaseUrl } from './config'
import { apiFetch } from './http'

export interface ReviewSummary {
  id: string
  pr_url: string
  repository_owner: string
  repository_name: string
  pr_number: number
  provider: 'OpenAI' | 'Anthropic' | 'Claude' | 'Gemini'
  model_identifier: string
  requested_model_identifier?: string | null
  summary: string | null
  status: 'pending' | 'completed' | 'failed'
  input_tokens: number | null
  output_tokens: number | null
  files_analyzed: number
  diff_characters_analyzed: number
  is_partial: boolean
  created_at: string
}

export interface ReviewListItem extends ReviewSummary { finding_count: number }
export interface ReviewPage { items: ReviewListItem[]; total: number; limit: number; offset: number }
export interface StoredFinding {
  id: string
  file_path: string
  severity: 'Critical' | 'High' | 'Medium' | 'Low'
  category: 'Bug' | 'Security' | 'Performance' | 'Maintainability'
  title: string
  explanation: string
  recommendation: string
  line_number: number | null
}
export interface StoredFile { id: string; file_path: string; analyzed: boolean; skip_reason: string | null }
export interface StoredReview extends ReviewSummary {
  findings: StoredFinding[]
  reviewed_files: StoredFile[]
  disclaimer: string
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const record = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null
const count = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const nullableText = (value: unknown) => value === null || typeof value === 'string'
const nullableCount = (value: unknown) => value === null || count(value)

function isSummary(value: unknown): value is ReviewSummary {
  if (!record(value)) return false
  return typeof value.id === 'string' && uuid.test(value.id)
    && ['pr_url', 'repository_owner', 'repository_name', 'model_identifier'].every(key => typeof value[key] === 'string')
    && (value.requested_model_identifier === undefined || nullableText(value.requested_model_identifier))
    && count(value.pr_number) && value.pr_number > 0
    && ['OpenAI', 'Anthropic', 'Claude', 'Gemini'].includes(value.provider as string)
    && ['pending', 'completed', 'failed'].includes(value.status as string)
    && nullableText(value.summary) && nullableCount(value.input_tokens) && nullableCount(value.output_tokens)
    && count(value.files_analyzed) && count(value.diff_characters_analyzed)
    && typeof value.is_partial === 'boolean'
    && typeof value.created_at === 'string' && Number.isFinite(Date.parse(value.created_at))
}

export function isFinding(value: unknown): value is StoredFinding {
  return record(value) && typeof value.id === 'string' && uuid.test(value.id)
    && ['file_path', 'title', 'explanation', 'recommendation'].every(key => typeof value[key] === 'string')
    && ['Critical', 'High', 'Medium', 'Low'].includes(value.severity as string)
    && ['Bug', 'Security', 'Performance', 'Maintainability'].includes(value.category as string)
    && (value.line_number === null || (count(value.line_number) && value.line_number > 0))
}

export function isFile(value: unknown): value is StoredFile {
  return record(value) && typeof value.id === 'string' && uuid.test(value.id)
    && typeof value.file_path === 'string' && typeof value.analyzed === 'boolean' && nullableText(value.skip_reason)
}

export class HistoryRequestError extends Error {
  constructor(message: string, readonly status: number | null = null) { super(message) }
}

async function read(path: string, signal: AbortSignal): Promise<unknown> {
  try {
    const response = await apiFetch(`${apiBaseUrl}${path}`, {
      method: 'GET', headers: { Accept: 'application/json' },
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]), redirect: 'error',
    })
    if (!response.ok) throw new HistoryRequestError(response.status === 404
      ? 'This saved review could not be found.'
      : 'Saved reviews are unavailable. Check that FastAPI and PostgreSQL are running, then try again.', response.status)
    return await response.json()
  } catch (failure) {
    if (failure instanceof HistoryRequestError) throw failure
    throw new HistoryRequestError('Could not load saved reviews. The request failed or timed out. Please try again.')
  }
}

export function isReviewListItem(value: unknown): value is ReviewListItem {
  return isSummary(value) && record(value) && count(value.finding_count)
}

export async function fetchReviewHistory(offset: number, signal: AbortSignal, limit = 10): Promise<ReviewPage> {
  if (!count(offset) || offset > 100000 || !count(limit) || limit < 1 || limit > 100) {
    throw new HistoryRequestError('Invalid review history pagination.')
  }
  const value = await read(`/api/reviews?limit=${limit}&offset=${offset}`, signal)
  if (!record(value) || !Array.isArray(value.items) || !value.items.every(isReviewListItem)
    || !count(value.total) || value.limit !== limit || value.offset !== offset || value.items.length > limit) {
    throw new HistoryRequestError('The backend returned an unexpected review history response.')
  }
  return value as unknown as ReviewPage
}

export async function fetchSavedReview(id: string, signal: AbortSignal): Promise<StoredReview> {
  if (!uuid.test(id)) throw new HistoryRequestError('This saved review address is invalid.', 404)
  const value = await read(`/api/reviews/${id}`, signal)
  if (!isSummary(value) || !record(value) || value.id.toLowerCase() !== id.toLowerCase()
    || !Array.isArray(value.findings) || !value.findings.every(isFinding)
    || !Array.isArray(value.reviewed_files) || !value.reviewed_files.every(isFile) || typeof value.disclaimer !== 'string') {
    throw new HistoryRequestError('The backend returned an unexpected saved review response.')
  }
  return value as unknown as StoredReview
}

export function savedReviewPath(location: string | null): string | null {
  const id = location?.match(/^\/api\/reviews\/([^/?#]+)$/)?.[1]
  return id && uuid.test(id) ? `/reviews/history/${id}` : null
}
