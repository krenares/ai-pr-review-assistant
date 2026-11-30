import { apiBaseUrl } from './config'

/** In-memory only: the CSRF token accompanies the HttpOnly session cookie on mutations. */
let csrfToken: string | null = null
let unauthorizedHandler: (() => void) | null = null
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export function setCsrfToken(token: string | null) { csrfToken = token }
export function setUnauthorizedHandler(handler: (() => void) | null) { unauthorizedHandler = handler }

/** Sends the session cookie, adds the CSRF header to mutations and reports expired sessions. */
export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? 'GET').toUpperCase()
  const headers = { ...(init.headers as Record<string, string> | undefined) }
  if (url === `${apiBaseUrl}/api/reviews/analyze` && method === 'POST' && typeof crypto !== 'undefined' && crypto.randomUUID) headers['X-Review-Request-ID'] = crypto.randomUUID()
  if (!SAFE_METHODS.has(method) && csrfToken) headers['X-CSRF-Token'] = csrfToken
  const response = await fetch(url, { ...init, headers, credentials: 'include' })
  if (response.status === 401 && !url.startsWith(`${apiBaseUrl}/api/auth/`)) unauthorizedHandler?.()
  return response
}
