import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { HistoryRequestError } from './reviewHistory'
import type { ReviewProvider } from './reviews'

export type ReadinessStatus = 'ready' | 'disabled' | 'missing_credentials' | 'unavailable' | 'busy' | 'cooldown'
export interface ProviderReadiness {
  provider: ReviewProvider
  enabled: boolean
  credential_present: boolean
  can_initiate: boolean
  status: ReadinessStatus
  retry_after_seconds: number | null
}
export interface AnalysisReadiness {
  scope: 'local_configuration_and_guard'
  generation_verified: false
  providers: ProviderReadiness[]
}
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const providers = ['openai', 'claude', 'gemini']
const statuses = ['ready', 'disabled', 'missing_credentials', 'unavailable', 'busy', 'cooldown']
export async function fetchAnalysisReadiness(signal: AbortSignal): Promise<AnalysisReadiness> {
  try {
    const response = await apiFetch(`${apiBaseUrl}/api/analysis-readiness`, {
      method: 'GET', headers: { Accept: 'application/json' }, cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
    })
    if (!response.ok) throw new Error('Unavailable')
    const value: unknown = await response.json()
    if (!record(value) || value.scope !== 'local_configuration_and_guard' || value.generation_verified !== false
      || !Array.isArray(value.providers) || value.providers.length !== 3
      || !value.providers.every((item, index) => record(item) && item.provider === providers[index]
        && typeof item.enabled === 'boolean' && typeof item.credential_present === 'boolean'
        && typeof item.can_initiate === 'boolean' && typeof item.status === 'string' && statuses.includes(item.status)
        && item.can_initiate === (item.status === 'ready')
        && (item.status !== 'ready' || (item.enabled && item.credential_present))
        && (item.status !== 'disabled' || !item.enabled)
        && (item.status !== 'missing_credentials' || (item.enabled && !item.credential_present))
        && (!['busy', 'cooldown'].includes(item.status) || (item.enabled && item.credential_present))
        && (item.status === 'cooldown' ? typeof item.retry_after_seconds === 'number'
          && Number.isSafeInteger(item.retry_after_seconds) && item.retry_after_seconds > 0 : item.retry_after_seconds === null))) {
      throw new Error('Invalid readiness response')
    }
    return value as unknown as AnalysisReadiness
  } catch {
    throw new HistoryRequestError('Analysis readiness is unavailable. Refresh readiness before analyzing.')
  }
}

export function readinessMessage(item: ProviderReadiness): string {
  switch (item.status) {
    case 'ready': return 'Local prerequisites are satisfied. Select a supported model and explicitly click Analyze; API charges may apply.'
    case 'disabled': return 'Live analysis is disabled for this provider. Explicit approval and server-side enabling are required.'
    case 'missing_credentials': return 'The selected provider is missing backend credentials. Configure them securely on the server.'
    case 'busy': return 'An analysis is already running. Wait for it to finish, then refresh readiness.'
    case 'cooldown': return `The analysis cooldown is active. Wait at least ${item.retry_after_seconds} seconds, then refresh readiness.`
    case 'unavailable': return 'Analysis is unavailable because the backend configuration is invalid. Check server configuration.'
  }
}
