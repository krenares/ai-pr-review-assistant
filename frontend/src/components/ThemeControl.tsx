import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import Icon from './Icon'
type Theme = 'system' | 'light' | 'dark'
const order: Theme[] = ['system', 'light', 'dark']
const labels: Record<Theme, string> = { system: 'System', light: 'Light', dark: 'Dark' }
const icons = { system: 'monitor', light: 'sun', dark: 'moon' } as const
export function validTheme(value: unknown): value is Theme { return value === 'light' || value === 'dark' || value === 'system' }
export default function ThemeControl() {
  const [theme, setTheme] = useState<Theme>('system')
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement | null>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  useEffect(() => {
    try { const saved = window.localStorage.getItem('pr-review-theme'); if (validTheme(saved)) setTheme(saved) } catch { /* System appearance remains usable when storage is blocked. */ }
  }, [])
  useEffect(() => { if (typeof document !== 'undefined') document.documentElement.dataset.theme = theme }, [theme])
  useEffect(() => {
    if (!open || typeof document === 'undefined' || typeof document.addEventListener !== 'function') return
    root.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus()
    const outside = (event: MouseEvent) => { if (root.current && !root.current.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('mousedown', outside); document.removeEventListener('keydown', escape) }
  }, [open])
  function select(value: Theme) {
    if (!validTheme(value)) return
    setTheme(value)
    setOpen(false)
    trigger.current?.focus()
    try { window.localStorage.setItem('pr-review-theme', value) } catch { /* Appearance still applies for this session. */ }
  }
  function moveFocus(event: ReactKeyboardEvent<HTMLDivElement>) {
    const items = [...(root.current?.querySelectorAll<HTMLElement>('[role="menuitemradio"]') ?? [])]
    const index = items.indexOf(document.activeElement as HTMLElement)
    const target = event.key === 'ArrowDown' ? (index + 1) % items.length : event.key === 'ArrowUp' ? (index - 1 + items.length) % items.length
      : event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : -1
    if (target < 0 || items.length === 0) return
    event.preventDefault(); items[target].focus()
  }
  return <div className="theme-menu" ref={root}>
    <button type="button" ref={trigger} className="theme-toggle" aria-label={`Appearance: ${labels[theme]}`} title={`Appearance: ${labels[theme]}`}
      aria-haspopup="menu" aria-expanded={open} aria-controls="theme-menu-list" data-theme-choice={theme}
      onClick={() => setOpen(value => !value)}><Icon name={icons[theme]} /><span className="theme-caret"><Icon name="chevronDown" /></span></button>
    {open && <div className="theme-menu-list" id="theme-menu-list" role="menu" aria-label="Appearance" onKeyDown={moveFocus}>
      {order.map(value => <button type="button" role="menuitemradio" aria-checked={theme === value} data-theme-choice={value} key={value}
        className="theme-menu-item" tabIndex={theme === value ? 0 : -1} onClick={() => select(value)}>
        <Icon name={icons[value]} /><span>{labels[value]}</span>{theme === value && <span className="theme-check"><Icon name="check" /></span>}
      </button>)}
    </div>}
  </div>
}
