import { useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import Icon from './Icon'
import ThemeControl from './ThemeControl'

export default function AuthLayout({ title, subtitle, children, footer }: {
  title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode
}) {
  return <main className="auth-shell" id="main">
    <header className="auth-header">
      <Link className="auth-brand" to="/login" aria-label="PR Review Assistant sign in">
        <span className="brand-mark"><Icon name="code" /></span><strong>PR Review Assistant</strong>
      </Link>
      <ThemeControl />
    </header>
    <section className="auth-card" aria-labelledby="auth-title">
      <h1 id="auth-title">{title}</h1>
      {subtitle && <p className="auth-subtitle">{subtitle}</p>}
      {children}
    </section>
    {footer && <p className="auth-footer">{footer}</p>}
  </main>
}

/** Password input with an accessible show/hide toggle. */
export function PasswordField({ id, label, value, onChange, autoComplete, disabled, describedBy, minLength }: {
  id: string; label: string; value: string; onChange: (value: string) => void; autoComplete: string
  disabled?: boolean; describedBy?: string; minLength?: number
}) {
  const [visible, setVisible] = useState(false)
  return <div className="auth-field">
    <label htmlFor={id}>{label}</label>
    <div className="password-input">
      <input id={id} type={visible ? 'text' : 'password'} value={value} onChange={event => onChange(event.target.value)}
        autoComplete={autoComplete} required maxLength={128} minLength={minLength} disabled={disabled} aria-describedby={describedBy}
        autoCapitalize="none" spellCheck={false} />
      <button type="button" className="password-toggle" aria-controls={id} aria-pressed={visible}
        aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`} onClick={() => setVisible(current => !current)}>
        {visible ? 'Hide' : 'Show'}</button>
    </div>
  </div>
}

export const PASSWORD_HINT = 'At least 12 characters. A passphrase of several words works well.'

export function passwordProblem(password: string, confirmation?: string): string | null {
  if (password.length < 12 || password.length > 128) return 'Use a password of 12–128 characters.'
  if (confirmation !== undefined && password !== confirmation) return 'The passwords do not match.'
  return null
}
