import { apiBaseUrl } from './config'
import { apiFetch, setCsrfToken } from './http'
import { HistoryRequestError } from './reviewHistory'

export type Role = 'admin' | 'user'
export type AccountStatus = 'pending' | 'active' | 'deactivated' | 'rejected'
export interface Account { id: string; email: string; display_name: string; role: Role; status: AccountStatus; created_at: string }
export interface AdminAccount extends Account { approved_at: string | null; last_login_at: string | null }
export interface SessionInfo { id: string; created_at: string; last_seen_at: string; expires_at: string; current: boolean }
export interface IssuedReset { reset_token: string; expires_at: string }
export type AccountAction = 'approve' | 'reject' | 'deactivate' | 'reactivate'

export class AuthRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const record = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null
const timestamp = (value: unknown) => typeof value === 'string' && Number.isFinite(Date.parse(value))

function isAccount(value: unknown): value is Account {
  return record(value) && typeof value.id === 'string' && uuid.test(value.id) && typeof value.email === 'string'
    && typeof value.display_name === 'string' && (value.role === 'admin' || value.role === 'user')
    && ['pending', 'active', 'deactivated', 'rejected'].includes(value.status as string) && timestamp(value.created_at)
}

const fallback: Record<number, string> = {
  400: 'The request could not be completed.', 401: 'Sign in to continue.', 403: 'You do not have access to this action.',
  404: 'Not found.', 409: 'This change conflicts with the account’s current state.', 422: 'Check the highlighted information.',
  429: 'Too many attempts. Try again later.', 503: 'Account services are temporarily unavailable.',
}

/** Backend auth messages are written to be user-safe; anything unexpected becomes a generic message. */
async function failure(response: Response): Promise<AuthRequestError> {
  let message = fallback[response.status] ?? 'Something went wrong. Try again.'
  try {
    const body: unknown = await response.json()
    const detail = record(body) ? body.detail : undefined
    if (typeof detail === 'string' && detail.length <= 200 && response.status < 500) message = detail
    else if (Array.isArray(detail) && response.status === 422) message = 'Check the highlighted information.'
  } catch { /* Keep the generic message. */ }
  return new AuthRequestError(message, response.status)
}

async function request<T>(path: string, init: RequestInit, validate: (value: unknown) => value is T, signal?: AbortSignal): Promise<T> {
  let response: Response
  try {
    response = await apiFetch(`${apiBaseUrl}${path}`, { ...init, signal, headers: { Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}) } })
  } catch {
    throw new AuthRequestError('The service could not be reached. Check your connection and try again.', 0)
  }
  if (!response.ok) throw await failure(response)
  let body: unknown = null
  if (response.status !== 204) {
    try { body = await response.json() } catch { throw new AuthRequestError('The service returned an unexpected response.', response.status) }
  }
  if (!validate(body)) throw new AuthRequestError('The service returned an unexpected response.', response.status)
  return body
}

const post = (body?: unknown): RequestInit => ({ method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
const isSession = (value: unknown): value is { user: Account; csrf_token: string } =>
  record(value) && isAccount(value.user) && typeof value.csrf_token === 'string' && value.csrf_token.length >= 32
const isMessage = (value: unknown): value is { message: string } => record(value) && typeof value.message === 'string'
const isNothing = (value: unknown): value is null => value === null

function remember(session: { user: Account; csrf_token: string }): Account {
  setCsrfToken(session.csrf_token)
  return session.user
}

export async function fetchSession(signal?: AbortSignal): Promise<Account> {
  return remember(await request('/api/auth/session', { method: 'GET' }, isSession, signal))
}
export async function login(email: string, password: string): Promise<Account> {
  return remember(await request('/api/auth/login', post({ email, password }), isSession))
}
export async function logout(): Promise<void> {
  try { await request('/api/auth/logout', post(), isNothing) } finally { setCsrfToken(null) }
}
export async function register(email: string, displayName: string, password: string): Promise<string> {
  return (await request('/api/auth/register', post({ email, display_name: displayName, password }), isMessage)).message
}
export async function confirmPasswordReset(token: string, password: string): Promise<string> {
  return (await request('/api/auth/password-reset/confirm', post({ token, password }), isMessage)).message
}
export async function changePassword(currentPassword: string, newPassword: string): Promise<Account> {
  return remember(await request('/api/account/password', post({ current_password: currentPassword, new_password: newPassword }), isSession))
}
export async function updateProfile(displayName: string): Promise<Account> {
  return request('/api/account/profile', post({ display_name: displayName }), isAccount)
}
export async function fetchSessions(signal?: AbortSignal): Promise<SessionInfo[]> {
  const isList = (value: unknown): value is SessionInfo[] => Array.isArray(value) && value.every(item => record(item)
    && typeof item.id === 'string' && timestamp(item.created_at) && timestamp(item.last_seen_at) && timestamp(item.expires_at) && typeof item.current === 'boolean')
  return request('/api/account/sessions', { method: 'GET' }, isList, signal)
}
export async function revokeOtherSessions(): Promise<string> {
  return (await request('/api/account/sessions/revoke-others', post(), isMessage)).message
}
export async function fetchAccounts(signal?: AbortSignal): Promise<AdminAccount[]> {
  const optionalTime = (value: unknown) => value === null || timestamp(value)
  const isList = (value: unknown): value is AdminAccount[] => Array.isArray(value) && value.every(item => isAccount(item)
    && optionalTime((item as unknown as Record<string, unknown>).approved_at) && optionalTime((item as unknown as Record<string, unknown>).last_login_at))
  return request('/api/admin/users', { method: 'GET' }, isList, signal)
}
const isAdminAccount = (value: unknown): value is AdminAccount => isAccount(value)
export async function changeAccountStatus(id: string, action: AccountAction): Promise<AdminAccount> {
  if (!uuid.test(id)) throw new AuthRequestError('Invalid account.', 400)
  return request(`/api/admin/users/${id}/${action}`, post(), isAdminAccount)
}
export async function changeAccountRole(id: string, role: Role): Promise<AdminAccount> {
  if (!uuid.test(id)) throw new AuthRequestError('Invalid account.', 400)
  return request(`/api/admin/users/${id}/role`, post({ role }), isAdminAccount)
}
export async function issuePasswordReset(id: string): Promise<IssuedReset> {
  if (!uuid.test(id)) throw new AuthRequestError('Invalid account.', 400)
  const isReset = (value: unknown): value is IssuedReset => record(value) && typeof value.reset_token === 'string' && timestamp(value.expires_at)
  return request(`/api/admin/users/${id}/password-reset`, post(), isReset)
}

/** Only same-app relative paths are accepted as post-login destinations. */
export function safeNextPath(value: string | null, fallback = '/dashboard'): string {
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.startsWith('/\\') || /[\u0000-\u001f]/.test(value)) return fallback
  if (/^\/(login|signup|reset-password)(\/|\?|#|$)/.test(value)) return fallback
  return value
}

/** Adapts auth failures to the shared resource hook, which keeps HistoryRequestError messages. */
export function asResourceError(error: unknown): never {
  if (error instanceof AuthRequestError) throw new HistoryRequestError(error.message, error.status)
  throw error
}

export interface AdminSummary {
  total: number; active: number; pending: number; deactivated: number; rejected: number
  active_admins: number; signed_in_last_7_days: number
}
export async function fetchAdminSummary(signal?: AbortSignal): Promise<AdminSummary> {
  const keys = ['total', 'active', 'pending', 'deactivated', 'rejected', 'active_admins', 'signed_in_last_7_days'] as const
  const isSummary = (value: unknown): value is AdminSummary => record(value)
    && keys.every(key => typeof value[key] === 'number' && Number.isSafeInteger(value[key]) && (value[key] as number) >= 0)
  return request('/api/admin/summary', { method: 'GET' }, isSummary, signal)
}
