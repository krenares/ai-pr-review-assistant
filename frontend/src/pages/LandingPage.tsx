import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { useAuth } from '../auth/AuthContext'
import FindingCard from '../components/FindingCard'
import Icon from '../components/Icon'
import type { IconName } from '../components/Icon'
import ReviewStatus from '../components/ReviewStatus'
import ThemeControl from '../components/ThemeControl'
import { homePathFor } from '../navigation'

const features: { icon: IconName; title: string; text: string }[] = [
  { icon: 'code', title: 'GitHub pull request analysis', text: 'Paste a public pull request URL to inspect changed files, diffs and change size before any review starts.' },
  { icon: 'review', title: 'AI-assisted reviews', text: 'Structured findings with severity, category, location and a recommended fix — from OpenAI, Claude or Gemini when enabled by your administrator.' },
  { icon: 'alert', title: 'Semgrep static analysis', text: 'Rule-based checks on the pull request and its baseline, with per-file coverage so you know exactly what was scanned.' },
  { icon: 'comparison', title: 'Provider comparison', text: 'See each provider’s latest saved review for the same pull request side by side, without starting new analysis.' },
  { icon: 'layers', title: 'Combined quality assessment', text: 'AI findings and static-analysis results in one report, each kept with its original source and coverage.' },
  { icon: 'history', title: 'Private review history', text: 'Every review and scan is saved to your account and visible only to you. Revisit findings any time.' },
]

const steps = [
  { title: 'Request access', text: 'Create an account with your name and email.' },
  { title: 'Get approved', text: 'An administrator reviews and approves every new account.' },
  { title: 'Review with confidence', text: 'Analyze pull requests and keep a private history of every result.' },
]

/** Illustrative only: static example content, clearly labelled, never real review data. */
function ProductPreview() {
  return <figure className="landing-preview" aria-labelledby="preview-caption">
    <div className="preview-window" inert>
      <div className="preview-chrome" aria-hidden="true"><span /><span /><span /></div>
      <div className="preview-body">
        <div className="preview-heading">
          <div><strong>example/project #42</strong><span className="muted">AI review · example</span></div>
          <span className="status-tag review-status status-tag--success">completed</span>
        </div>
        <ReviewStatus severities={['High', 'Medium', 'Low']} coverage="complete" scope="AI review" />
        <ul className="analysis-findings">
          <FindingCard severity="High" title="User input reaches a shell command" path="src/deploy.py" category="Security"
            location="Source line 18" explanation="Example finding." fix="Example fix." />
          <FindingCard severity="Medium" title="Retry loop never stops on timeout" path="src/client.ts" category="Bug"
            location="Source line 52" explanation="Example finding." fix="Example fix." />
        </ul>
      </div>
    </div>
    <figcaption id="preview-caption">Illustrative example of a saved review. Findings are suggestions to verify, not merge approvals.</figcaption>
  </figure>
}

export default function LandingPage() {
  const { state, user } = useAuth()
  const home = homePathFor(user?.role)
  const [menuOpen, setMenuOpen] = useState(false)
  const signedIn = state.status === 'authenticated'
  const known = state.status !== 'loading'
  const guest = known && !signedIn  // No call-to-action flashes while the session is being checked.

  useEffect(() => {
    if (typeof document !== 'undefined') document.title = 'PR Review Assistant — AI and static analysis for pull requests'
  }, [])

  const actions = !known ? null : signedIn
    ? <Link className="button-primary" to={home}>Go to Dashboard</Link>
    : <><Link className="button-secondary" to="/login">Log in</Link><Link className="button-primary" to="/signup">Sign up</Link></>

  return <div className="landing">
    <a className="skip-link" href="#main">Skip to main content</a>
    <header className="landing-nav">
      <div className="landing-container landing-nav-inner">
        <Link className="auth-brand" to="/" aria-label="PR Review Assistant home">
          <span className="brand-mark"><Icon name="code" /></span><strong>PR Review Assistant</strong>
        </Link>
        <nav className="landing-links" aria-label="Homepage sections">
          <a href="#features">Features</a><a href="#how-it-works">How it works</a>
        </nav>
        <div className="landing-actions">
          <ThemeControl />
          <div className="landing-desktop-actions">{actions}</div>
          <button type="button" className="mobile-menu-button landing-menu-button" aria-expanded={menuOpen} aria-controls="landing-mobile-menu"
            aria-label={menuOpen ? 'Close menu' : 'Open menu'} onClick={() => setMenuOpen(open => !open)}><Icon name="menu" /></button>
        </div>
      </div>
      {menuOpen && <div className="landing-mobile-menu" id="landing-mobile-menu">
        <nav aria-label="Homepage sections (mobile)">
          <a href="#features" onClick={() => setMenuOpen(false)}>Features</a>
          <a href="#how-it-works" onClick={() => setMenuOpen(false)}>How it works</a>
        </nav>
        <div className="landing-mobile-actions">{actions}</div>
      </div>}
    </header>

    <main id="main">
      <section className="landing-hero" aria-labelledby="hero-title">
        <div className="landing-container hero-grid">
          <div className="hero-copy">
            <p className="eyebrow">Pull request review workspace</p>
            <h1 id="hero-title">Review pull requests with AI and static analysis, side by side.</h1>
            <p className="hero-lede">Inspect a GitHub pull request, get structured findings with recommended fixes, check it with Semgrep rules,
              and compare results — with every review saved privately to your account.</p>
            <div className="hero-actions">
              {signedIn && <Link className="button-primary hero-primary" to={home}>Go to Dashboard</Link>}
              {guest && <><Link className="button-primary hero-primary" to="/signup">Request access</Link>
                <Link className="button-secondary hero-secondary" to="/login">Log in</Link></>}
            </div>
            {guest && <p className="hero-note"><Icon name="info" /><span>New accounts are reviewed and approved by an administrator before first sign-in.</span></p>}
          </div>
          <ProductPreview />
        </div>
      </section>

      <section className="landing-section" id="features" aria-labelledby="features-title">
        <div className="landing-container">
          <div className="section-intro">
            <p className="eyebrow">Features</p>
            <h2 id="features-title">Everything you need to review a change thoroughly</h2>
            <p>AI suggestions and rule-based checks work best together. Each result keeps its source, so you always know where a finding came from.</p>
          </div>
          <ul className="feature-grid">
            {features.map(feature => <li className="feature-card" key={feature.title}>
              <span className="metric-icon" aria-hidden="true"><Icon name={feature.icon} /></span>
              <h3>{feature.title}</h3><p>{feature.text}</p>
            </li>)}
          </ul>
        </div>
      </section>

      <section className="landing-section landing-section--alt" id="how-it-works" aria-labelledby="steps-title">
        <div className="landing-container">
          <div className="section-intro">
            <p className="eyebrow">How it works</p>
            <h2 id="steps-title">From request to review in three steps</h2>
          </div>
          <ol className="step-grid">
            {steps.map((step, index) => <li key={step.title}>
              <span className="step-number" aria-hidden="true">{index + 1}</span>
              <div><h3>{step.title}</h3><p>{step.text}</p></div>
            </li>)}
          </ol>
        </div>
      </section>

      <section className="landing-section" aria-labelledby="trust-title">
        <div className="landing-container trust-grid">
          <div>
            <h2 id="trust-title">Built for careful reviewers</h2>
            <p className="muted">Findings point you to what deserves attention. They are a starting point for your review, never an automatic approval.</p>
          </div>
          <ul className="trust-list">
            <li><Icon name="check" /><span><strong>Private by default.</strong> Your reviews and scans are visible only to your account.</span></li>
            <li><Icon name="check" /><span><strong>Analysis on request.</strong> Nothing runs until an administrator starts a review or scan.</span></li>
            <li><Icon name="check" /><span><strong>Honest coverage.</strong> Partial or unknown coverage is shown clearly, never hidden behind a score.</span></li>
          </ul>
        </div>
      </section>

      <section className="landing-cta" aria-labelledby="cta-title">
        <div className="landing-container cta-inner">
          <div><h2 id="cta-title">{signedIn ? 'Pick up where you left off' : 'Ready to review your next pull request?'}</h2>
            <p>{signedIn ? 'Your saved reviews and scans are waiting in your dashboard.' : 'Request access today. An administrator will approve your account.'}</p></div>
          {signedIn ? <Link className="button-primary hero-primary" to={home}>Go to Dashboard</Link>
            : guest && <div className="hero-actions"><Link className="button-primary hero-primary" to="/signup">Request access</Link>
              <Link className="button-secondary hero-secondary" to="/login">Log in</Link></div>}
        </div>
      </section>
    </main>

    <footer className="landing-footer">
      <div className="landing-container footer-inner">
        <Link className="auth-brand" to="/"><span className="brand-mark"><Icon name="code" /></span><strong>PR Review Assistant</strong></Link>
        <nav aria-label="Footer">
          <a href="#features">Features</a><a href="#how-it-works">How it works</a>
          {signedIn && <Link to={home}>Dashboard</Link>}
          {guest && <><Link to="/login">Log in</Link><Link to="/signup">Sign up</Link></>}
        </nav>
        <p className="muted">AI-assisted findings require developer verification.</p>
      </div>
    </footer>
  </div>
}
