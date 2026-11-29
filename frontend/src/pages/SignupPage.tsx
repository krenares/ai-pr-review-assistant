import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { register } from '../api/auth'
import AuthLayout, { PASSWORD_HINT, PasswordField, passwordProblem } from '../components/AuthLayout'

export default function SignupPage() {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const problem = !name.trim() ? 'Enter your name.' : passwordProblem(password, confirmation)
    if (problem) { setError(problem); return }
    setPending(true); setError(null)
    try {
      setDone(await register(email.trim(), name.trim(), password))
      setPassword(''); setConfirmation('')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The request could not be sent.')
    } finally { setPending(false) }
  }

  if (done) return <AuthLayout title="Request received" footer={<Link className="text-link" to="/login">Back to sign in</Link>}>
    <p className="notice notice--info" role="status">{done}</p>
    <p className="auth-help">You can sign in once an administrator has approved your account.</p>
  </AuthLayout>

  return <AuthLayout title="Request access" subtitle="An administrator reviews every new account before it can sign in."
    footer={<>Already approved? <Link className="text-link" to="/login">Sign in</Link></>}>
    <form className="auth-form" onSubmit={submit}>
      <div className="auth-field"><label htmlFor="signup-name">Name</label>
        <input id="signup-name" autoComplete="name" required maxLength={100} value={name} onChange={event => setName(event.target.value)} disabled={pending} /></div>
      <div className="auth-field"><label htmlFor="signup-email">Email</label>
        <input id="signup-email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={event => setEmail(event.target.value)} disabled={pending} /></div>
      <PasswordField id="signup-password" label="Password" value={password} onChange={setPassword} autoComplete="new-password"
        disabled={pending} describedBy="signup-password-hint" minLength={12} />
      <p className="input-help" id="signup-password-hint">{PASSWORD_HINT}</p>
      <PasswordField id="signup-confirm" label="Confirm password" value={confirmation} onChange={setConfirmation}
        autoComplete="new-password" disabled={pending} minLength={12} />
      {error && <p className="pr-error" role="alert">{error}</p>}
      <button type="submit" className="button-primary auth-submit" disabled={pending || !email.trim() || !password || !confirmation}>
        {pending ? 'Sending request…' : 'Request access'}</button>
    </form>
  </AuthLayout>
}
