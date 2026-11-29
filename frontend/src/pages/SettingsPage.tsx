import BackendStatus from '../components/BackendStatus'
import { apiBaseUrl } from '../api/config'
import { applicationName } from '../navigation'
import PageHeader from '../components/PageHeader'

function displayApiBaseUrl(value: string): string {
  if (value === '') return 'Same origin (/api)'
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
  return <>
    <PageHeader id="settings-title" title="Settings" description="Integrations and connection details. Change the theme from the header." />
    <section className="panel settings-panel"><h2>{applicationName}</h2>
      <dl className="settings-list">
        <div><dt>AI providers</dt><dd>OpenAI · Anthropic Claude · Google Gemini</dd></div>
        <div><dt>Static analysis</dt><dd>Semgrep Community Edition</dd></div>
        <div><dt>Saved results</dt><dd>Review History · Scan History · Combined Assessment</dd></div>
        <div><dt>Review comments</dt><dd>Preview and copy saved findings. Publication is optional and disabled by default.</dd></div>
      </dl>
      <p className="input-help">Listing an integration does not confirm live access. Selecting a model never enables them automatically.</p>
    </section>
    <section className="panel settings-panel"><h2>Analysis controls</h2><p>Reviews run only when requested. Provider access and usage limits are managed on the server.</p><p className="input-help">Check the selected provider’s availability in New Review. Model discovery does not verify billing, quota or generation access.</p></section>
    <section className="panel settings-panel"><h2>Connection</h2><p>Read-only service information for troubleshooting.</p><details><summary>Connection diagnostics</summary>
      <BackendStatus /><dl className="settings-list"><div><dt>API address</dt><dd><code>{displayApiBaseUrl(apiBaseUrl)}</code></dd></div><div><dt>Storage</dt><dd>PostgreSQL</dd></div><div><dt>Application</dt><dd>React · FastAPI</dd></div></dl>
      <p className="input-help">Credentials and connection query parameters are hidden.</p>
    </details></section>
  </>
}
