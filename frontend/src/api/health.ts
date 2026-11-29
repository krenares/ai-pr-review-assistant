import { apiBaseUrl } from './config'
import { apiFetch } from './http'

export async function checkBackendHealth(signal: AbortSignal): Promise<boolean> {
  const response = await apiFetch(`${apiBaseUrl}/health`, {
    signal,
    cache: 'no-store',
  })

  if (!response.ok) return false

  const data: unknown = await response.json()
  return (
    typeof data === 'object' &&
    data !== null &&
    'status' in data &&
    data.status === 'ok'
  )
}
