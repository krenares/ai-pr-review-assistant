import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { resendVerification, verifyEmail } from '../api/auth'
import type { VerificationStatus } from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import AuthLayout from '../components/AuthLayout'

/**
 * Verification tokens arrive in the URL fragment, which browsers never send to servers.
 * Confirmation needs an explicit click so link scanners that prefetch the page cannot use it.
 */
export default function VerifyEmailPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { refresh } = useAuth()
  const [token] = useState(() => new URLSearchParams(location.hash.replace(/^#/, '')).get('token') ?? '')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<{ status: VerificationStatus; message: string } | null>(null)
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState<string | null>(null)

  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true })
  }, [location.hash, location.pathname, navigate])

  async function confirm() {
    if (pending) return
    setPending(true); setError(null)
    try {
      const outcome = await verifyEmail(token)
      setResult(outcome)
      if (outcome.status === 'email_changed') refresh()  // Every session ended; resync the app.
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The email address could not be verified.')
    } finally { setPending(false) }
  }

  async function resend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setPending(true); setError(null)
    try { setSent(await resendVerification(email.trim())) }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'A new link could not be requested.') }
    finally { setPending(false) }
  }

  const back = <Link className="text-link" to="/login">Back to sign in</Link>
  if (result) return <AuthLayout title={result.status === 'email_changed' ? 'Email address changed' : 'Email verified'}
    footer={<Link className="text-link" to="/login">Go to sign in</Link>}>
    <p className="notice notice--info" role="status">{result.message}</p>
  </AuthLayout>
  if (token) return <AuthLayout title="Confirm your email address" subtitle="This link works once." footer={back}>
    {error && <p className="pr-error" role="alert">{error}</p>}
    <button type="button" className="button-primary auth-submit" disabled={pending} onClick={() => void confirm()}>
      {pending ? 'Confirming…' : 'Confirm email address'}</button>
  </AuthLayout>
  return <AuthLayout title="Verify your email" subtitle="Request a new verification link. Earlier links stop working." footer={back}>
    {sent ? <p className="notice notice--info" role="status">{sent}</p> : <form className="auth-form" onSubmit={resend}>
      <div className="auth-field"><label htmlFor="verify-email">Email</label>
        <input id="verify-email" type="email" autoComplete="email" required maxLength={254} value={email}
          onChange={event => setEmail(event.target.value)} disabled={pending} /></div>
      {error && <p className="pr-error" role="alert">{error}</p>}
      <button type="submit" className="button-primary auth-submit" disabled={pending || !email.trim()}>
        {pending ? 'Sending…' : 'Send verification link'}</button>
    </form>}
  </AuthLayout>
}
