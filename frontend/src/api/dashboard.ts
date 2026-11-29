import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { HistoryRequestError, isReviewListItem } from './reviewHistory'
import type { ReviewListItem } from './reviewHistory'

export interface DashboardSummary {
  scope: 'saved_ai_reviews'
  total_saved_reviews: number
  total_saved_ai_findings: number
  reviews_by_provider: { provider: 'OpenAI' | 'Anthropic' | 'Gemini'; saved_reviews: number }[]
  recent_reviews: ReviewListItem[]
  recent_limit: 5
}
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const count = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const providers = ['OpenAI', 'Anthropic', 'Gemini']

export async function fetchDashboard(signal: AbortSignal): Promise<DashboardSummary> {
  try {
    const response = await apiFetch(`${apiBaseUrl}/api/dashboard`, {
      method: 'GET', headers: { Accept: 'application/json' }, redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
    })
    if (!response.ok) throw new HistoryRequestError('Saved dashboard data is unavailable. Check FastAPI and PostgreSQL, then try again.', response.status)
    const data: unknown = await response.json()
    if (!record(data) || data.scope !== 'saved_ai_reviews'
      || !count(data.total_saved_reviews) || !count(data.total_saved_ai_findings)
      || !Array.isArray(data.reviews_by_provider) || data.reviews_by_provider.length !== 3
      || !data.reviews_by_provider.every((item, index) => record(item) && item.provider === providers[index] && count(item.saved_reviews))
      || data.reviews_by_provider.reduce((sum, item) => sum + item.saved_reviews, 0) !== data.total_saved_reviews
      || data.recent_limit !== 5 || !Array.isArray(data.recent_reviews) || data.recent_reviews.length > 5
      || !data.recent_reviews.every(isReviewListItem)
      || new Set(data.recent_reviews.map(item => item.id)).size !== data.recent_reviews.length) {
      throw new HistoryRequestError('The backend returned an unexpected dashboard response.')
    }
    return data as unknown as DashboardSummary
  } catch (error) {
    if (error instanceof HistoryRequestError) throw error
    throw new HistoryRequestError('Could not load dashboard data. The request failed or timed out; try again.')
  }
}
