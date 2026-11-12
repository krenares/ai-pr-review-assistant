import EmptyState from '../components/EmptyState'

export default function ComparisonPage() {
  return (
    <>
      <EmptyState icon="comparison" title="Different perspectives. One comparison."
        description="Future reviews will compare recommendations from OpenAI, Anthropic Claude, and Google Gemini here. No AI providers are connected, and no comparison results are available yet." />
      <section className="provider-grid" aria-label="Planned AI providers">
        {['OpenAI', 'Anthropic Claude', 'Google Gemini'].map((provider) => (
          <article className="panel provider-card" key={provider}>
            <span className="status-tag">Planned integration</span><h2>{provider}</h2><p className="muted small-text">Not connected. Results will appear after integration.</p>
          </article>
        ))}
      </section>
    </>
  )
}
