import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { AuthRequestError } from './auth'

export interface GitHubConnection {
  configured: boolean; available: boolean; connected: boolean
  login: string | null; scopes: string[]; connected_at: string | null
}
export interface GitHubRepository { full_name: string; private: boolean; html_url: string; updated_at: string | null }

const record = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null
const fallback: Record<number, string> = {
  400: 'The current password is incorrect.', 401: 'Sign in to continue.', 403: 'The request could not be verified. Reload the page and try again.',
  404: 'No GitHub account is connected.', 409: 'Reconnect GitHub to continue.', 429: 'Too many attempts. Try again later.',
  502: 'GitHub could not be reached. Try again.', 503: 'GitHub connections are not available on this server.', 504: 'GitHub timed out. Try again.',
}

async function request<T>(path: string, init: RequestInit, validate: (value: unknown) => value is T, signal?: AbortSignal): Promise<T> {
  let response: Response
  try {
    response = await apiFetch(`${apiBaseUrl}${path}`, { ...init, signal, headers: { Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}) } })
  } catch { throw new AuthRequestError('The service could not be reached. Check your connection and try again.', 0) }
  let body: unknown = null
  try { body = await response.json() } catch { /* handled below */ }
  if (!response.ok) {
    const detail = record(body) ? body.detail : undefined
    throw new AuthRequestError(typeof detail === 'string' && detail.length <= 200 ? detail : fallback[response.status] ?? 'Something went wrong. Try again.', response.status)
  }
  if (!validate(body)) throw new AuthRequestError('The service returned an unexpected response.', response.status)
  return body
}

const login = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/
const isConnection = (value: unknown): value is GitHubConnection => record(value) && typeof value.configured === 'boolean'
  && typeof value.available === 'boolean' && typeof value.connected === 'boolean'
  && (value.login === null || (typeof value.login === 'string' && login.test(value.login)))
  && (!value.connected || value.available && typeof value.login==='string')
  && Array.isArray(value.scopes) && value.scopes.every(scope => typeof scope === 'string')
  && (value.connected_at === null || (typeof value.connected_at === 'string' && Number.isFinite(Date.parse(value.connected_at))))

export function fetchGitHubConnection(signal?: AbortSignal): Promise<GitHubConnection> {
  return request('/api/github/connection', { method: 'GET' }, isConnection, signal)
}

/** Only GitHub's own authorization endpoint is ever followed. */
export function isGitHubAuthorizationUrl(value: unknown): value is string {
  if (typeof value !== 'string') return false
  try {
    const url = new URL(value)
    return !url.username && !url.password && !url.hash && url.protocol === 'https:' && url.host === 'github.com' && url.pathname === '/login/oauth/authorize'
      && ['client_id','state','code_challenge','code_challenge_method'].every(k=>url.searchParams.getAll(k).length===1)
      && /^[A-Za-z0-9._-]{4,100}$/.test(url.searchParams.get('client_id')??'')
      && /^[A-Za-z0-9_-]{20,128}$/.test(url.searchParams.get('state')??'')
      && /^[A-Za-z0-9_-]{43}$/.test(url.searchParams.get('code_challenge')??'')
      && url.searchParams.get('code_challenge_method') === 'S256'
  } catch { return false }
}

export async function startGitHubConnection(currentPassword: string): Promise<string> {
  const isStart = (value: unknown): value is { authorization_url: string } => record(value) && isGitHubAuthorizationUrl(value.authorization_url)
  return (await request('/api/github/oauth/start', { method: 'POST', body: JSON.stringify({ current_password: currentPassword }) }, isStart)).authorization_url
}

export async function disconnectGitHub(currentPassword: string): Promise<{ message: string; revoked_on_github: boolean }> {
  const isResult = (value: unknown): value is { message: string; revoked_on_github: boolean } => record(value)
    && typeof value.message === 'string' && typeof value.revoked_on_github === 'boolean'
  return request('/api/github/connection/disconnect', { method: 'POST', body: JSON.stringify({ current_password: currentPassword }) }, isResult)
}

const repoName = /^[A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100}$/
export function fetchGitHubRepositories(signal?: AbortSignal): Promise<GitHubRepository[]> {
  const isList = (value: unknown): value is GitHubRepository[] => Array.isArray(value) && value.every(item => record(item)
    && typeof item.full_name === 'string' && repoName.test(item.full_name) && typeof item.private === 'boolean'
    && item.html_url === `https://github.com/${item.full_name}` && (item.updated_at === null || typeof item.updated_at === 'string'))
  return request('/api/github/repositories', { method: 'GET' }, isList, signal)
}

/** Fixed vocabulary from the OAuth callback redirect; anything else is ignored. */
export const connectionOutcomes: Record<string, { tone: 'success' | 'error'; text: string }> = {
  connected: { tone: 'success', text: 'GitHub connected.' },
  denied: { tone: 'error', text: 'GitHub authorization was cancelled. Nothing was connected.' },
  invalid: { tone: 'error', text: 'That GitHub authorization link is invalid or was already used. Start again.' },
  expired: { tone: 'error', text: 'The GitHub authorization took too long. Start again.' },
  session: { tone: 'error', text: 'Finish GitHub authorization in the same browser session that started it.' },
  already_linked: { tone: 'error', text: 'That GitHub account is already connected to another user here.' },
  failed: { tone: 'error', text: 'GitHub did not complete the connection. Nothing was saved; try again.' },
  unavailable: { tone: 'error', text: 'GitHub connections are not available on this server.' },
}
