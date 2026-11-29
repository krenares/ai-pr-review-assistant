import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import type { ReviewProvider } from './reviews'

export interface ModelOption {
  id: string
  availability: 'listed' | 'unverified' | 'unavailable'
  selectable: boolean
  is_default: boolean
  compatibility: 'supported' | 'requires_adapter' | 'incompatible' | 'unknown'
  reason: string
  recommended: boolean
}
export interface ModelCatalog {
  provider: ReviewProvider
  default_model: string | null
  status: 'discovered' | 'fallback' | 'missing_credentials' | 'empty' | 'configuration_error' | 'partial'
  models: ModelOption[]
  message: string
  cache_seconds: number
  discovery_complete: boolean | null
  discovered_count: number
  pages_fetched: number
  omitted_invalid_ids: number
  hidden_count: number
  policy_version: string
}
export class ModelCatalogError extends Error {}
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const modelId = (v: unknown): v is string => typeof v === 'string' && /^[A-Za-z0-9._:/-]{1,512}$/.test(v)
export async function fetchModelCatalog(provider: ReviewProvider, signal: AbortSignal): Promise<ModelCatalog> {
  try {
    const response = await apiFetch(apiBaseUrl + '/api/models?provider=' + provider, {
      method: 'GET', headers: { Accept: 'application/json' }, redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(12_000)]),
    })
    if (!response.ok) throw new ModelCatalogError('Model discovery is unavailable. Try loading the catalog again.')
    const data: unknown = await response.json()
    if (!record(data) || data.provider !== provider
      || !['discovered', 'fallback', 'missing_credentials', 'empty', 'configuration_error', 'partial'].includes(data.status as string)
      || typeof data.message !== 'string' || typeof data.cache_seconds !== 'number'
      || !Number.isInteger(data.cache_seconds) || data.cache_seconds < 0 || data.cache_seconds > 300
      || !(data.discovery_complete === null || typeof data.discovery_complete === 'boolean')
      || !['discovered_count', 'pages_fetched', 'omitted_invalid_ids', 'hidden_count'].every(key => Number.isInteger(data[key]) && (data[key] as number) >= 0)
      || typeof data.policy_version !== 'string'
      || !Array.isArray(data.models) || data.models.length > 10001
      || !data.models.every(m => record(m) && modelId(m.id)
        && ['listed', 'unverified', 'unavailable'].includes(m.availability as string)
        && typeof m.selectable === 'boolean' && typeof m.is_default === 'boolean'
        && ['supported', 'requires_adapter', 'incompatible', 'unknown'].includes(m.compatibility as string)
        && typeof m.recommended === 'boolean' && (!m.recommended || m.selectable && m.compatibility === 'supported')
        && typeof m.reason === 'string' && m.reason.length <= 512
        && (!m.selectable || m.availability !== 'unavailable' && m.compatibility === 'supported'
          && /^[A-Za-z0-9._:-]{1,100}$/.test(m.id as string)))
      || new Set(data.models.map(m => m.id)).size !== data.models.length
      || !(data.default_model === null || modelId(data.default_model)
        && data.models.some(m => m.id === data.default_model && m.selectable && m.is_default))) {
      throw new ModelCatalogError('The backend returned an invalid model catalog.')
    }
    return data as unknown as ModelCatalog
  } catch (failure) {
    if (failure instanceof ModelCatalogError) throw failure
    throw new ModelCatalogError('Could not load models. Check the backend connection and try again.')
  }
}
