import { Fragment, createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { AuthRequestError, fetchSession, login as signIn, logout as signOut } from '../api/auth'
import type { Account } from '../api/auth'
import { setCsrfToken, setUnauthorizedHandler } from '../api/http'
import { homePathFor } from '../navigation'

export type AuthState =
  | { status: 'loading' }
  | { status: 'anonymous'; notice?: string }
  | { status: 'unavailable'; message: string }
  | { status: 'authenticated'; user: Account }

export interface AuthValue {
  state: AuthState
  user: Account | null
  isAdmin: boolean
  login: (email: string, password: string) => Promise<Account>
  logout: () => Promise<void>
  refresh: () => void
  setUser: (user: Account) => void
}

const AuthContext = createContext<AuthValue | null>(null)

export function AuthProvider({ children, initial }: { children: ReactNode; initial?: AuthState }) {
  const [state, setState] = useState<AuthState>(initial ?? { status: 'loading' })
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (initial && version === 0) return
    const controller = new AbortController()
    setState(current => current.status === 'authenticated' ? current : { status: 'loading' })
    fetchSession(controller.signal).then(user => setState({ status: 'authenticated', user }))
      .catch(error => {
        if (controller.signal.aborted) return
        setCsrfToken(null)
        setState(error instanceof AuthRequestError && error.status === 401 ? { status: 'anonymous' }
          : { status: 'unavailable', message: error instanceof Error ? error.message : 'Account services are unavailable.' })
      })
    return () => controller.abort()
  }, [initial, version])

  useEffect(() => {
    // Any protected request answered with 401 means the session ended elsewhere.
    setUnauthorizedHandler(() => {
      setCsrfToken(null)
      setState(current => current.status === 'authenticated' ? { status: 'anonymous', notice: 'Your session ended. Sign in again to continue.' } : current)
    })
    return () => setUnauthorizedHandler(null)
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const user = await signIn(email, password)
    setState({ status: 'authenticated', user })
    return user
  }, [])
  const logout = useCallback(async () => {
    try { await signOut() } finally { setState({ status: 'anonymous', notice: 'You have signed out.' }) }
  }, [])
  const refresh = useCallback(() => setVersion(value => value + 1), [])
  const setUser = useCallback((user: Account) => setState({ status: 'authenticated', user }), [])

  const value = useMemo<AuthValue>(() => {
    const user = state.status === 'authenticated' ? state.user : null
    return { state, user, isAdmin: user?.role === 'admin', login, logout, refresh, setUser }
  }, [state, login, logout, refresh, setUser])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider.')
  return value
}

function FullPageStatus({ title, children }: { title: string; children?: ReactNode }) {
  return <main className="auth-shell" id="main"><section className="auth-card auth-status" role="status">
    <span className="auth-spinner" aria-hidden="true" /><h1>{title}</h1>{children}</section></main>
}

/** Protected workspace: anonymous visitors go to sign-in and come back afterwards. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { state, refresh } = useAuth()
  const location = useLocation()
  if (state.status === 'loading') return <FullPageStatus title="Checking your session…" />
  if (state.status === 'unavailable') return <main className="auth-shell" id="main"><section className="auth-card" role="alert">
    <h1>Sign-in is unavailable</h1><p className="muted">{state.message}</p>
    <button type="button" className="button-primary auth-submit" onClick={refresh}>Try again</button></section></main>
  if (state.status === 'anonymous') {
    const next = `${location.pathname}${location.search}`
    return <Navigate to={`/login${next && next !== '/' ? `?next=${encodeURIComponent(next)}` : ''}`} replace state={{ notice: state.notice }} />
  }
  // Remount the workspace per account so no previous user's data stays in memory.
  return <Fragment key={state.user.id}>{children}</Fragment>
}

export function RequireAdmin({ children }: { children: ReactNode }) {
  const { isAdmin } = useAuth()
  if (!isAdmin) return <section className="panel empty-panel" role="alert"><h3>Administrator access required</h3>
    <p className="muted">This area is limited to administrators. Your saved reviews and scans remain available.</p></section>
  return <>{children}</>
}

/** Sign-in pages redirect away once a session exists. */
export function PublicOnly({ children }: { children: ReactNode }) {
  const { state } = useAuth()
  if (state.status === 'loading') return <FullPageStatus title="Checking your session…" />
  if (state.status === 'authenticated') return <Navigate to={homePathFor(state.user.role)} replace />
  return <>{children}</>
}
