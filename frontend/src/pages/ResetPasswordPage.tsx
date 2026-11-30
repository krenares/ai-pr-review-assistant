import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { confirmPasswordReset } from '../api/auth'
import AuthLayout, { PASSWORD_HINT, PasswordField, passwordProblem } from '../components/AuthLayout'

/** Reset tokens arrive in the URL fragment, which browsers never send to servers or in Referer headers. */
export default function ResetPasswordPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const [token] = useState(() => new URLSearchParams(location.hash.replace(/^#/, '')).get('token') ?? '')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  useEffect(() => {
    // Remove the single-use token from the address bar and history once it is in memory.
    if (location.hash) navigate(location.pathname, { replace: true })
  }, [location.hash, location.pathname, navigate])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const problem = passwordProblem(password, confirmation)
    if (problem) { setError(problem); return }
    setPending(true); setError(null)
    try {
      setDone(await confirmPasswordReset(token, password))
      setPassword(''); setConfirmation('')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The password could not be reset.')
    } finally { setPending(false) }
  }

  if (done) return <AuthLayout title="Password updated" footer={<Link className="text-link" to="/login">Go to sign in</Link>}>
    <p className="notice notice--info" role="status">{done}</p>
  </AuthLayout>
  if (!token) return <AuthLayout title="Reset link required" footer={<Link className="text-link" to="/login">Back to sign in</Link>}>
    <p className="muted">Open the complete single-use link from your email or from an administrator. Links expire after 30 minutes.</p>
    <p className="auth-help"><Link className="text-link" to="/forgot-password">Request a new link</Link></p>
  </AuthLayout>
  return <AuthLayout title="Choose a new password" subtitle="This link works once. Every existing session will be signed out."
    footer={<Link className="text-link" to="/login">Back to sign in</Link>}>
    <form className="auth-form" onSubmit={submit}>
      <PasswordField id="reset-password" label="New password" value={password} onChange={setPassword} autoComplete="new-password"
        disabled={pending} describedBy="reset-password-hint" minLength={12} />
      <p className="input-help" id="reset-password-hint">{PASSWORD_HINT}</p>
      <PasswordField id="reset-confirm" label="Confirm new password" value={confirmation} onChange={setConfirmation}
        autoComplete="new-password" disabled={pending} minLength={12} />
      {error && <p className="pr-error" role="alert">{error}</p>}
      <button type="submit" className="button-primary auth-submit" disabled={pending || !password || !confirmation}>
        {pending ? 'Updating…' : 'Update password'}</button>
    </form>
  </AuthLayout>
}
