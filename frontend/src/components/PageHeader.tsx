import type { ReactNode } from 'react'
import { Link } from 'react-router'

/** Page-level context below the top bar, which already shows the visible page title. */
export default function PageHeader({ id, title, description, back, children }: {
  id: string; title: string; description?: ReactNode; back?: { to: string; label: string }; children?: ReactNode
}) {
  return <header className="page-header">
    <div className="page-header-text">
      {back && <Link className="back-link" to={back.to}><span aria-hidden="true">←</span> {back.label}</Link>}
      <h2 id={id} className="sr-only">{title}</h2>
      {description && <p className="page-lede">{description}</p>}
    </div>
    {children && <div className="page-actions">{children}</div>}
  </header>
}
