import type { IconName } from './components/Icon'

export const navigation: { to: string; title: string; icon: IconName }[] = [
  { to: '/dashboard', title: 'Dashboard', icon: 'dashboard' },
  { to: '/reviews/new', title: 'New Review', icon: 'review' },
  { to: '/reviews/history', title: 'Review History', icon: 'history' },
  { to: '/comparison', title: 'AI Comparison', icon: 'comparison' },
  { to: '/static-analysis', title: 'Static Analysis', icon: 'code' },
  { to: '/quality-assessment', title: 'Combined Assessment', icon: 'comparison' },
  { to: '/settings', title: 'Settings', icon: 'settings' },
]

export const applicationName = 'AI-Powered Pull Request Review & Software Quality Assistant'
