import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { safeNextPath } from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import { homePathFor } from '../navigation'
import AuthLayout, { PasswordField } from '../components/AuthLayout'

export default function LoginPage() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [search] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const notice = (location.state as { notice?: string } | null)?.notice

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setPending(true); setError(null)
    try {
      const user = await login(email.trim(), password)
      // A requested page wins; otherwise administrators land on administration, members on their dashboard.
      navigate(safeNextPath(search.get('next'), homePathFor(user.role)), { replace: true })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Sign-in failed. Try again.')
      setPassword('')
    } finally { setPending(false) }
  }

  return <AuthLayout title="Sign in" subtitle="Review pull requests and revisit your saved analyses."
    footer={<>New here? <Link className="text-link" to="/signup">Request access</Link></>}>
    {notice && !error && <p className="notice notice--info" role="status">{notice}</p>}
    <form className="auth-form" onSubmit={submit} noValidate={false}>
      <div className="auth-field"><label htmlFor="login-email">Email</label>
        <input id="login-email" type="email" autoComplete="username" required maxLength={254} value={email}
          onChange={event => setEmail(event.target.value)} disabled={pending} aria-describedby={error ? 'login-error' : undefined} /></div>
      <PasswordField id="login-password" label="Password" value={password} onChange={setPassword}
        autoComplete="current-password" disabled={pending} describedBy={error ? 'login-error' : undefined} />
      {error && <p className="pr-error" id="login-error" role="alert">{error}
        {error.startsWith('Verify your email') && <> <Link className="text-link" to="/verify-email">Send a new link</Link></>}</p>}
      <button type="submit" className="button-primary auth-submit" disabled={pending || !email.trim() || !password}>
        {pending ? 'Signing in…' : 'Sign in'}</button>
    </form>
    <p className="auth-help"><Link className="text-link" to="/forgot-password">Forgot your password?</Link></p>
  </AuthLayout>
}
