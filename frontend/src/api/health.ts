const apiBaseUrl = (
  import.meta.env.VITE_API_BASE_URL?.trim() || 'http://127.0.0.1:8000'
).replace(/\/+$/, '')

export async function checkBackendHealth(signal: AbortSignal): Promise<boolean> {
  const response = await fetch(`${apiBaseUrl}/health`, {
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
