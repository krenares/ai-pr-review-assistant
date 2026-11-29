import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { Link } from 'react-router'
import { useAuth } from '../auth/AuthContext'
import Icon from './Icon'

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]!.toUpperCase()).join('') || '?'

export default function UserMenu() {
  const { user, isAdmin, logout } = useAuth()
  const [open, setOpen] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const root = useRef<HTMLDivElement | null>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (!open || typeof document === 'undefined' || typeof document.addEventListener !== 'function') return
    root.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const outside = (event: MouseEvent) => { if (root.current && !root.current.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('mousedown', outside); document.removeEventListener('keydown', escape) }
  }, [open])

  function moveFocus(event: ReactKeyboardEvent<HTMLDivElement>) {
    const items = [...(root.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    const index = items.indexOf(document.activeElement as HTMLElement)
    const target = event.key === 'ArrowDown' ? (index + 1) % items.length : event.key === 'ArrowUp' ? (index - 1 + items.length) % items.length
      : event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : -1
    if (target < 0 || items.length === 0) return
    event.preventDefault(); items[target].focus()
  }

  if (!user) return null
  return <div className="theme-menu user-menu" ref={root}>
    <button type="button" ref={trigger} className="user-trigger" aria-haspopup="menu" aria-expanded={open} aria-controls="user-menu-list"
      aria-label={`Account menu for ${user.display_name}`} onClick={() => setOpen(value => !value)}>
      <span className="avatar" aria-hidden="true">{initials(user.display_name)}</span>
    </button>
    {open && <div className="theme-menu-list user-menu-list" id="user-menu-list" role="menu" aria-label="Account" onKeyDown={moveFocus}>
      <div className="user-menu-identity"><strong>{user.display_name}</strong><span>{user.email}</span>
        {isAdmin && <span className="provider-chip">Administrator</span>}</div>
      <Link role="menuitem" className="theme-menu-item" to="/account" onClick={() => setOpen(false)}><Icon name="user" /><span>Account</span></Link>
      {isAdmin && <Link role="menuitem" className="theme-menu-item" to="/admin/users" onClick={() => setOpen(false)}><Icon name="users" /><span>Users</span></Link>}
      <button type="button" role="menuitem" className="theme-menu-item" disabled={signingOut}
        onClick={() => { setSigningOut(true); void logout() }}><Icon name="logout" /><span>{signingOut ? 'Signing out…' : 'Sign out'}</span></button>
    </div>}
  </div>
}
