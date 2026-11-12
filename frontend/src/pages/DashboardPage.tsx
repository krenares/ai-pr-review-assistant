import { Link } from 'react-router'
import BackendStatus from '../components/BackendStatus'
import Icon from '../components/Icon'
import type { IconName } from '../components/Icon'

const metrics: { title: string; description: string; icon: IconName }[] = [
  { title: 'Total Reviews', description: 'Review totals will appear when persistence is available.', icon: 'history' },
  { title: 'Findings Detected', description: 'Findings will appear when code analysis is connected.', icon: 'review' },
  { title: 'AI Models Available', description: 'Model availability will appear after AI integrations.', icon: 'comparison' },
]

export default function DashboardPage() {
  return (
    <>
      <section className="welcome-panel">
        <div>
          <p className="eyebrow">Your code review workspace</p>
          <h2>Better reviews start<br className="desktop-break" /> with context.</h2>
          <p>Explore public GitHub pull requests, understand what changed, and inspect code diffs in one place. AI-powered recommendations and software quality analysis are planned for future milestones.</p>
          <Link to="/reviews/new" className="button-primary">Start a new review <span aria-hidden="true">↗</span></Link>
        </div>
        <div className="connection-card">
          <span className="connection-icon"><Icon name="code" /></span>
          <h3>Workspace connection</h3>
          <p>Your backend powers public pull request retrieval.</p>
          <BackendStatus />
        </div>
      </section>

      <section className="metric-grid" aria-label="Review overview">
        {metrics.map((metric) => (
          <article className="panel metric-card" key={metric.title}>
            <div className="metric-heading"><h2>{metric.title}</h2><Icon name={metric.icon} /></div>
            <p className="metric-value">Not available yet</p>
            <p className="muted small-text">{metric.description}</p>
          </article>
        ))}
      </section>

      <div className="overview-grid">
        <section className="panel">
          <div className="panel-heading"><h2>Workspace capabilities</h2><span className="muted small-text">Current milestone</span></div>
          <div className="capability-row"><span className="capability-icon"><Icon name="review" /></span><div><h3>Public pull request exploration</h3><p>Metadata, changed files, and expandable code diffs.</p></div><span className="status-tag available">Available</span></div>
          <div className="capability-row"><span className="capability-icon"><Icon name="history" /></span><div><h3>Review history</h3><p>A place for completed reviews once persistence is added.</p></div><span className="status-tag">Planned</span></div>
          <div className="capability-row"><span className="capability-icon"><Icon name="comparison" /></span><div><h3>AI-powered insights</h3><p>Recommendations and provider comparisons in future steps.</p></div><span className="status-tag">Planned</span></div>
        </section>
        <section className="panel getting-started">
          <p className="eyebrow">Start with a pull request</p>
          <h2>From URL to code context.</h2>
          <ol><li>Open New Review.</li><li>Paste a public GitHub pull request URL.</li><li>Fetch its details and explore the changes.</li></ol>
          <Link to="/reviews/new" className="text-link">Open Pull Request Explorer <span aria-hidden="true">→</span></Link>
          <p className="muted small-text">Retrieval is available now. Reviews are not analyzed or saved yet.</p>
        </section>
      </div>
    </>
  )
}
