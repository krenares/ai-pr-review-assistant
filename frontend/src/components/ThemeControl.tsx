import { useEffect, useState } from 'react'
import Icon from './Icon'
type Theme = 'system' | 'light' | 'dark'
const order: Theme[] = ['system', 'light', 'dark']
const labels: Record<Theme, string> = { system: 'System', light: 'Light', dark: 'Dark' }
const icons = { system: 'monitor', light: 'sun', dark: 'moon' } as const
export function validTheme(value: unknown): value is Theme { return value === 'light' || value === 'dark' || value === 'system' }
export default function ThemeControl() {
  const [theme, setTheme] = useState<Theme>('system')
  useEffect(() => {
    try { const saved = window.localStorage.getItem('pr-review-theme'); if (validTheme(saved)) setTheme(saved) } catch { /* System appearance remains usable when storage is blocked. */ }
  }, [])
  function select(value: Theme) {
    if (!validTheme(value)) return
    setTheme(value)
    try { window.localStorage.setItem('pr-review-theme', value) } catch { /* Appearance still applies for this session. */ }
  }
  useEffect(() => { if (typeof document !== 'undefined') document.documentElement.dataset.theme = theme }, [theme])
  const next = order[(order.indexOf(theme) + 1) % order.length]
  const description = `Appearance: ${labels[theme]}. Switch to ${labels[next]}.`
  return <button type="button" className="theme-toggle" aria-label={description} title={description}
    data-theme-choice={theme} onClick={() => select(next)}><Icon name={icons[theme]} /></button>
}
