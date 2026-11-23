export default function ModelIdentity({ actual, requested }: { actual: string; requested?: string | null }) {
  return <span className="model-identity">Returned: <code>{actual}</code>
    <span className="input-help"> · Requested: {requested ? <code>{requested}</code> : 'Not recorded (historical review)'}</span>
  </span>
}
