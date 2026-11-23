import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'
import Icon from '../components/Icon'
import { applicationName, navigation } from '../navigation'

export default function DashboardLayout() {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const heading = useRef<HTMLHeadingElement>(null)
  const pageTitle = location.pathname.startsWith('/reviews/history/') ? 'Saved Review'
    : location.pathname.replace(/\/$/, '') === '/quality-assessment' ? 'Combined Quality Assessment'
    : location.pathname.replace(/\/$/, '') === '/static-analysis/history' ? 'Static Analysis History'
    : location.pathname.startsWith('/static-analysis/history/') ? 'Saved Static Scan'
    : navigation.find((item) => item.to === location.pathname.replace(/\/$/, ''))?.title ?? 'Page not found'

  useEffect(() => {
    document.title = `${pageTitle} | PR / Quality Assistant`
    heading.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
    setMobileOpen(false)
  }, [location.pathname, pageTitle])

  const menuVisible = mobileOpen

  return (
    <div className={`dashboard-shell${collapsed ? ' sidebar-collapsed' : ''}${menuVisible ? ' mobile-nav-open' : ''}`}>
      <a className="skip-link" href="#main">Skip to main content</a>
      <aside className="sidebar">
        <Link className="sidebar-brand" to="/dashboard" aria-label="PR / Quality Assistant dashboard" onClick={() => setMobileOpen(false)}>
          <span className="brand-mark"><Icon name="code" /></span>
          <span className="sidebar-label"><strong>PR / Quality</strong><small>Review workspace</small></span>
        </Link>
        <p className="nav-label sidebar-label">WORKSPACE</p>
        <nav id="app-navigation" aria-label="Main navigation">
          {navigation.map((item) => (
            <NavLink to={item.to} end={!['/reviews/history', '/static-analysis', '/quality-assessment'].includes(item.to)} key={item.to} aria-label={item.title} title={collapsed ? item.title : undefined}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
              <Icon name={item.icon} /><span className="sidebar-label">{item.title}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <p className="sidebar-label">Master’s capstone project<br /><span>Built one milestone at a time.</span></p>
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
          <p className="application-name">{applicationName}</p>
          <h1 ref={heading} tabIndex={-1}>{pageTitle}</h1>
        </div>
        <span className="workspace-badge">Capstone workspace</span>
      </header>

      <main id="main" className="page-main" tabIndex={-1}>
        <div className="page-content"><Outlet /></div>
        <footer className="workspace-footer">AI-assisted review · Human-led decisions</footer>
      </main>
    </div>
  )
}
