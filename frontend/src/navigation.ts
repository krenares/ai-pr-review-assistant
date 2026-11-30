import type { IconName } from './components/Icon'

export type NavigationGroup = 'Overview' | 'Reviews' | 'Analysis' | 'Workspace' | 'Administration' | 'My Workspace'
export type NavigationItem = { to: string; title: string; icon: IconName; group: NavigationGroup; adminOnly?: true }

/** Member navigation (also the source of the personal workspace items administrators see). */
export const navigation: NavigationItem[] = [
  { to: '/dashboard', title: 'Dashboard', icon: 'dashboard', group: 'Overview' },
  { to: '/reviews/new', title: 'New Review', icon: 'review', group: 'Reviews', adminOnly: true },
  { to: '/reviews/history', title: 'Review History', icon: 'history', group: 'Reviews' },
  { to: '/comparison', title: 'AI Comparison', icon: 'comparison', group: 'Analysis' },
  { to: '/static-analysis', title: 'Static Analysis', icon: 'code', group: 'Analysis' },
  { to: '/quality-assessment', title: 'Combined Assessment', icon: 'layers', group: 'Analysis' },
  { to: '/settings', title: 'Settings', icon: 'settings', group: 'Workspace' },
]

/** Administrators: platform administration first, then their own private review workspace. */
export const adminNavigation: NavigationItem[] = [
  { to: '/admin', title: 'Admin Dashboard', icon: 'shield', group: 'Administration' },
  { to: '/admin/users', title: 'Users', icon: 'users', group: 'Administration' },
  ...navigation.map(item => ({ ...item, group: 'My Workspace' as const, title: item.to === '/dashboard' ? 'My Dashboard' : item.title })),
]

export const navigationFor = (isAdmin: boolean) => isAdmin ? adminNavigation : navigation.filter(item => !item.adminOnly)

/** Default destination after sign-in or when opening the workspace. */
export const homePathFor = (role: string | undefined) => role === 'admin' ? '/admin' : '/dashboard'

export const applicationName = 'PR Review Assistant'
