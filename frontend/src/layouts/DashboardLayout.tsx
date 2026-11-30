import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'
import ThemeControl from '../components/ThemeControl'
import UserMenu from '../components/UserMenu'
import { useAuth } from '../auth/AuthContext'
import Icon from '../components/Icon'
import { adminNavigation, applicationName, homePathFor, navigationFor } from '../navigation'

export default function DashboardLayout() {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const { isAdmin, user } = useAuth()
  // Role-specific navigation; the API enforces the same rules independently.
  const items = navigationFor(isAdmin)
  const heading = useRef<HTMLHeadingElement>(null)
  const pageTitle = location.pathname.endsWith('/github-comments') ? 'GitHub Comments' : location.pathname.startsWith('/reviews/history/') ? 'Saved Review'
    : location.pathname.replace(/\/$/, '') === '/quality-assessment' ? 'Combined Assessment'
    : location.pathname.replace(/\/$/, '') === '/static-analysis/history' ? 'Static Analysis History'
    : location.pathname.startsWith('/static-analysis/history/') ? 'Saved Static Scan'
    : location.pathname.replace(/\/$/, '') === '/account' ? 'Account'
    : [...items, ...adminNavigation].find((item) => item.to === location.pathname.replace(/\/$/, ''))?.title ?? 'Page not found'

  useEffect(() => {
    document.title = `${pageTitle} | PR Review Assistant`
    heading.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
    setMobileOpen(false)
  }, [location.pathname, pageTitle])

  const menuVisible = mobileOpen
  const path = location.pathname.replace(/\/$/, '') || '/'
  const section = items.find(item => path === item.to || path.startsWith(`${item.to}/`))
  const groups = [...new Set(items.map(item => item.group))]

  return (
    <div className={`dashboard-shell${collapsed ? ' sidebar-collapsed' : ''}${menuVisible ? ' mobile-nav-open' : ''}`}>
      <a className="skip-link" href="#main">Skip to main content</a>
      <aside className="sidebar">
        <Link className="sidebar-brand" to={homePathFor(user?.role)} aria-label="PR Review Assistant home" onClick={() => setMobileOpen(false)}>
          <span className="brand-mark"><Icon name="code" /></span>
          <span className="sidebar-label"><strong>PR Review Assistant</strong><small>Code review workspace</small></span>
        </Link>
        <nav id="app-navigation" aria-label="Main navigation">
          {groups.map(group => <div className="nav-group" key={group}>
            {group !== 'Overview' && <p className="nav-label sidebar-label">{group}</p>}
            {items.filter(item => item.group === group).map((item) => (
              <NavLink to={item.to} end={!['/reviews/history', '/static-analysis', '/quality-assessment'].includes(item.to)} key={item.to} aria-label={item.title} title={collapsed ? item.title : undefined}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
                <Icon name={item.icon} /><span className="sidebar-label">{item.title}</span>
              </NavLink>
            ))}
          </div>)}
        </nav>
        <div className="sidebar-bottom">
          <button type="button" className="sidebar-toggle" onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!collapsed} aria-controls="app-navigation">
            <span className={collapsed ? 'rotate-icon' : ''}><Icon name="chevron" /></span>
            <span className="sidebar-label">Collapse sidebar</span>
          </button>
        </div>
      </aside>

      <header className="topbar">
        <button type="button" className="mobile-menu-button" aria-label={menuVisible ? 'Close navigation' : 'Open navigation'}
          aria-expanded={menuVisible} aria-controls="app-navigation"
          onClick={() => setMobileOpen(!menuVisible)}>
          <Icon name="menu" />
        </button>
        <div className="topbar-titles">
          <p className="application-name">{path === '/account' ? 'Workspace' : section?.group === 'Overview' || !section ? applicationName : section.group}</p>
          <h1 ref={heading} tabIndex={-1}>{pageTitle}</h1>
        </div>
        <div className="topbar-actions">{isAdmin && path !== '/reviews/new' && <Link className="button-primary topbar-new" to="/reviews/new"><Icon name="plus" />New review</Link>}
          <ThemeControl /><UserMenu /></div>
      </header>

      <main id="main" className="page-main" tabIndex={-1}>
        <div className="page-content"><Outlet /></div>
      </main>
    </div>
  )
}
