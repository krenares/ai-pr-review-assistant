import { Link } from 'react-router'
import Icon from './Icon'
import type { IconName } from './Icon'

interface EmptyStateProps {
  icon: IconName
  title: string
  description: string
  actionLabel?: string
  actionTo?: string
}

export default function EmptyState({ icon, title, description, actionLabel, actionTo }: EmptyStateProps) {
  return (
    <section className="panel empty-state">
      <span className="empty-state-icon"><Icon name={icon} /></span>
      <p className="eyebrow">A foundation for what’s next</p>
      <h2>{title}</h2>
      <p>{description}</p>
      {actionLabel && actionTo && <Link className="button-primary" to={actionTo}>{actionLabel}</Link>}
    </section>
  )
}
