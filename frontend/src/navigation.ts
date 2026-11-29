import type { IconName } from './components/Icon'

export type NavigationGroup = 'Overview' | 'Reviews' | 'Analysis' | 'Workspace'
export const navigation: { to: string; title: string; icon: IconName; group: NavigationGroup }[] = [
  { to: '/dashboard', title: 'Dashboard', icon: 'dashboard', group: 'Overview' },
  { to: '/reviews/new', title: 'New Review', icon: 'review', group: 'Reviews' },
  { to: '/reviews/history', title: 'Review History', icon: 'history', group: 'Reviews' },
  { to: '/comparison', title: 'AI Comparison', icon: 'comparison', group: 'Analysis' },
  { to: '/static-analysis', title: 'Static Analysis', icon: 'code', group: 'Analysis' },
  { to: '/quality-assessment', title: 'Combined Assessment', icon: 'layers', group: 'Analysis' },
  { to: '/settings', title: 'Settings', icon: 'settings', group: 'Workspace' },
]

export const applicationName = 'PR Review Assistant'
