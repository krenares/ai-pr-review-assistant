import BackendStatus from './components/BackendStatus'
import PullRequestExplorer from './components/PullRequestExplorer'

const capabilities = [
  {
    number: '01',
    title: 'Understand the changes',
    description: 'Analyze GitHub pull requests to put proposed code changes in context.',
  },
  {
    number: '02',
    title: 'Identify potential defects',
    description: 'Highlight potential bugs and software quality concerns for closer review.',
  },
  {
    number: '03',
    title: 'Make informed improvements',
    description: 'Provide AI-generated recommendations to support developer decisions.',
  },
]

export default function App() {
  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to main content</a>
      <header className="site-header">
        <div className="container header-content">
          <span className="brand">PR / Quality Assistant</span>
          <span className="project-label">Master’s capstone project</span>
        </div>
      </header>

      <main id="main" className="container">
        <section className="intro" aria-labelledby="page-title">
          <p className="eyebrow">Thoughtful reviews. Better software.</p>
          <h1 id="page-title">AI-Powered Pull Request Review &amp; Software Quality Assistant</h1>
          <p className="intro-description">
            A development assistant that will analyze GitHub pull requests,
            identify potential defects, and provide AI-generated recommendations
            to help developers improve code quality.
          </p>
          <BackendStatus />
          <a className="overview-link" href="#planned-capabilities">
            Explore the project <span aria-hidden="true">↗</span>
          </a>
        </section>

        <section className="capabilities" id="planned-capabilities" aria-labelledby="capabilities-title">
          <div className="section-heading">
            <h2 id="capabilities-title">A clearer path from change to confidence.</h2>
            <p>Planned capabilities</p>
          </div>
          <div className="capability-grid">
            {capabilities.map((capability) => (
              <article className="capability" key={capability.number}>
                <span className="capability-number" aria-hidden="true">{capability.number}</span>
                <h3>{capability.title}</h3>
                <p>{capability.description}</p>
              </article>
            ))}
          </div>
        </section>

        <PullRequestExplorer />

        <aside className="project-status" aria-labelledby="status-title">
          <h2 id="status-title">Building the foundation</h2>
          <p>
            Public pull request retrieval is available below the project overview.
            Static analysis and AI recommendations will be added in future milestones.
          </p>
        </aside>
      </main>

      <footer className="site-footer">
        <div className="container footer-content">
          <span>PR / Quality Assistant</span>
          <span>AI-assisted review · Human-led decisions</span>
        </div>
      </footer>
    </div>
  )
}
