/** Display only the location supplied by the API; never infer a line. */
export default function FindingLocation({ line, kind }: { line: number | null; kind: 'patch' | 'source' }) {
  if (line === null) return <span>{kind === 'patch' ? 'Patch location unavailable' : 'Source location unavailable'} — no line inferred.</span>
  return <span>{kind === 'patch' ? `Diff line ${line} (patch position, not source line)` : `Source line ${line}`}</span>
}

export function SavedPartialNotice() {
  return <aside className="notice notice--warning"><strong>Partial PR analysis</strong>
    <p>Input coverage or finding locations were incomplete or uncertain. Original warnings are not stored; this flag alone does not establish that files were omitted.</p>
  </aside>
}
