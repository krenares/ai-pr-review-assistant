import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { requestPasswordReset } from '../api/auth'
import AuthLayout from '../components/AuthLayout'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sent, setSent] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setPending(true); setError(null)
    try { setSent(await requestPasswordReset(email.trim())) }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'A reset link could not be requested.') }
    finally { setPending(false) }
  }

  return <AuthLayout title="Reset your password" subtitle="We’ll email a single-use link to the address on your account."
    footer={<Link className="text-link" to="/login">Back to sign in</Link>}>
    {sent ? <p className="notice notice--info" role="status">{sent}</p> : <form className="auth-form" onSubmit={submit}>
      <div className="auth-field"><label htmlFor="forgot-email">Email</label>
        <input id="forgot-email" type="email" autoComplete="email" required maxLength={254} value={email}
          onChange={event => setEmail(event.target.value)} disabled={pending} /></div>
      {error && <p className="pr-error" role="alert">{error}</p>}
      <button type="submit" className="button-primary auth-submit" disabled={pending || !email.trim()}>
        {pending ? 'Sending…' : 'Email me a reset link'}</button>
    </form>}
    <p className="auth-help">No email? An administrator can also issue a reset link.</p>
  </AuthLayout>
}
