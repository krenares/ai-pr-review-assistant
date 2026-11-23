import BackendStatus from '../components/BackendStatus'
import { apiBaseUrl } from '../api/config'
import { applicationName } from '../navigation'

function displayApiBaseUrl(value: string): string {
  try {
    const url = new URL(value)
    // Only display public connection information, excluding embedded credentials.
    if (!['http:', 'https:'].includes(url.protocol)) return 'Invalid API URL configuration'
    return `${url.origin}${url.pathname.replace(/\/$/, '')}`
  } catch {
    return 'Invalid API URL configuration'
  }
}

export default function SettingsPage() {
  return (
    <>
      <div className="page-introduction"><p className="eyebrow">Workspace information</p><p>Application details and the current backend connection. Configuration is managed through local environment settings.</p></div>
      <section className="panel settings-panel">
        <h2>Application</h2>
        <dl className="settings-list">
          <div><dt>Name</dt><dd>{applicationName}</dd></div>
          <div><dt>Project</dt><dd>Master’s capstone · Incremental MVP</dd></div>
          <div><dt>Frontend</dt><dd>React · TypeScript · Vite</dd></div>
          <div><dt>Backend</dt><dd>Python · FastAPI</dd></div>
          <div><dt>Pull requests</dt><dd>GitHub REST API · Public repository metadata and changed-code diffs</dd></div>
          <div><dt>AI review integrations</dt><dd>OpenAI · Anthropic Claude · Google Gemini, with compatible model selection</dd></div>
          <div><dt>Static analysis</dt><dd>Local Semgrep Community Edition · Trusted multi-language rules</dd></div>
          <div><dt>Saved results</dt><dd>PostgreSQL · AI review and static scan history, saved details, comparison and quality assessment</dd></div>
        </dl>
      </section>
      <section className="panel settings-panel">
        <h2>Backend connection</h2>
        <BackendStatus />
        <dl className="settings-list"><div><dt>API base URL</dt><dd><code>{displayApiBaseUrl(apiBaseUrl)}</code></dd></div></dl>
        <p className="muted small-text">Configured by VITE_API_BASE_URL. The local default is http://127.0.0.1:8000. Restart Vite after changing frontend environment settings. Credentials and URL query parameters are hidden here.</p>
      </section>
      <p className="muted small-text">These settings are informational. Listing an integration does not confirm live access, quota, or enabled analysis. AI reviews require an explicit user action and server-side enabling; model selection never enables them automatically. Account management and authentication are not implemented.</p>
    </>
  )
}
