export default function ModelIdentity({ actual, requested }: { actual: string; requested?: string | null }) {
  return <span className="model-identity"><code>{actual}</code>
    {requested ? requested !== actual && <span className="muted"> · requested <code>{requested}</code></span>
      : <span className="muted"> · Requested model: Not recorded</span>}
  </span>
}
