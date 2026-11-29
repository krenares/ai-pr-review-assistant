import { useEffect, useState } from 'react'
type Theme = 'system' | 'light' | 'dark'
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
  return <label className="theme-control"><span className="sr-only">Appearance</span><select aria-label="Appearance" value={theme} onChange={e => select(e.target.value as Theme)}><option value="system">System theme</option><option value="light">Light theme</option><option value="dark">Dark theme</option></select></label>
}
