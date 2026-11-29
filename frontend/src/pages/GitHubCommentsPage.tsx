import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router'
import PageHeader from '../components/PageHeader'
import { prepareComments, previewComments, publishComments } from '../api/githubComments'
import type { PreparedComments, CommentSelection, CommentPreview, CommentPublication } from '../api/githubComments'

type Edit = CommentSelection & { selected: boolean; discarded: boolean }
export default function GitHubCommentsPage() {
  const { reviewId = '' } = useParams()
  const [draft, setDraft] = useState<PreparedComments | null>(null)
  const [edits, setEdits] = useState<Edit[]>([])
  const [preview, setPreview] = useState<CommentPreview | null>(null)
  const previewRef = useRef<CommentPreview | null>(null)
  const request = useRef<AbortController | null>(null)
  const focusAfterMove = useRef<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmation, setConfirmation] = useState('')
  const [acknowledged, setAcknowledged] = useState(false)
  const [outcome, setOutcome] = useState<CommentPublication | null>(null)
  const [attempted, setAttempted] = useState(false)
  const [copy, setCopy] = useState<string | null>(null)
  const [copyText, setCopyText] = useState('')
  useEffect(() => {
    request.current?.abort(); request.current = null; previewRef.current = null
    setDraft(null); setEdits([]); setPreview(null); setConfirmation(''); setAcknowledged(false); setOutcome(null); setAttempted(false); setError(null); setLoading(false); setCopy(null); setCopyText('')
    return () => request.current?.abort()
  }, [reviewId])
  useEffect(() => {
    if (focusAfterMove.current && typeof document !== 'undefined') document.getElementById(focusAfterMove.current)?.focus()
    focusAfterMove.current = null
  }, [edits])
  function invalidate() { previewRef.current = null; setPreview(null); setConfirmation(''); setAcknowledged(false) }
  function change(id: string, update: Partial<Edit>) { invalidate(); setEdits(rows => rows.map(e => e.finding_id === id ? { ...e, ...update } : e)) }
  async function action(work: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return
    const controller = new AbortController(); request.current = controller; setLoading(true); setError(null)
    try { await work(controller.signal) } catch (e) { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Comment request failed.') }
    finally { if (request.current === controller) request.current = null; if (!controller.signal.aborted) setLoading(false) }
  }
  async function prepare() {
    invalidate(); setOutcome(null); setAttempted(false); setCopy(null); setCopyText('')
    await action(async signal => { const data = await prepareComments(reviewId, signal); if (signal.aborted) return; setDraft(data); setEdits(data.entries.map(e => ({ finding_id: e.finding_id, body: e.body, location_id: null, location_confirmed: false, selected: false, discarded: false }))) })
  }
  const selected = edits.filter(e => e.selected && !e.discarded)
  async function showPreview() {
    if (!draft?.draft_id) return
    invalidate()
    await action(async signal => { const data = await previewComments(reviewId, draft.draft_id!, selected.map(({ finding_id, body, location_id, location_confirmed }) => ({ finding_id, body, location_id, location_confirmed })), signal); if (!signal.aborted) { if (data.repository !== draft.repository || data.pr_number !== draft.pr_number || data.head_sha !== draft.head_sha) throw new Error('The preview target changed. Prepare a new draft.'); previewRef.current = data; setPreview(data) } })
  }
  async function publish() {
    const current = previewRef.current
    if (!current || attempted || !current.publication_enabled || !acknowledged || confirmation !== current.confirmation_phrase) return
    setAttempted(true)
    await action(async signal => { const data = await publishComments(reviewId, current, confirmation, acknowledged, signal); if (!signal.aborted) setOutcome(data) })
  }
  async function copyComments(text: string) {
    setCopyText(text)
    try { if (typeof navigator === 'undefined' || !navigator.clipboard) throw new Error(); await navigator.clipboard.writeText(text); setCopy('Copied to clipboard.') }
    catch { setCopy('Clipboard unavailable. Select and copy the text below.') }
  }
  function card(edit: Edit) {
    const entry = draft!.entries.find(e => e.finding_id === edit.finding_id)!
    const options = draft!.locations.filter(l => entry.eligible_location_ids.includes(l.id))
    const field = `comment-${edit.finding_id}`
    return <article className="comment-card" key={edit.finding_id}>
      <label className="comment-check"><input type="checkbox" checked={edit.selected} disabled={loading || attempted} onChange={e => change(edit.finding_id, { selected: e.target.checked })} /> Select this finding</label>
      <p className="input-help"><code>{entry.file_path}</code>{entry.historical_line !== null && ` · Historical source line ${entry.historical_line} (not verified against this revision)`}</p>
      <label htmlFor={`${field}-body`}>Suggested comment</label>
      <textarea id={`${field}-body`} rows={8} maxLength={6000} value={edit.body} disabled={loading || attempted} onChange={e => change(edit.finding_id, { body: e.target.value })} />
      <label htmlFor={`${field}-location`}>Current GitHub target</label>
      <select id={`${field}-location`} value={edit.location_id ?? ''} disabled={loading || attempted} onChange={e => { focusAfterMove.current = `${field}-location`; change(edit.finding_id, { location_id: e.target.value || null, location_confirmed: false }) }}>
        <option value="">General PR comment — no verified current line</option>
        {options.map(l => <option key={l.id} value={l.id}>{l.path} · {l.side === 'LEFT' ? 'Removed' : 'Added'} line {l.line}: {l.text}</option>)}
      </select>
      {edit.location_id && <label className="comment-check"><input type="checkbox" checked={edit.location_confirmed} disabled={loading || attempted} onChange={e => change(edit.finding_id, { location_confirmed: e.target.checked })} /> I verified this finding applies to this current changed line.</label>}
      {options.length === 0 && <p className="input-help">No safely verified changed-line target is available for this saved file. Keep this as a general comment.</p>}
      <div className="comment-actions"><button className="button-secondary" type="button" onClick={() => void copyComments(edit.body)}>Copy suggestion</button><button className="button-secondary" type="button" disabled={loading || attempted} onClick={() => { focusAfterMove.current = 'comment-prepare-button'; change(edit.finding_id, { discarded: true, selected: false }) }}>Discard suggestion</button></div>
    </article>
  }
  return <section className="saved-review github-comments" aria-labelledby="github-comments-title">
    <PageHeader id="github-comments-title" title="Prepare GitHub Comments" back={{ to: `/reviews/history/${reviewId}`, label: 'Saved review' }}
      description="Turn saved findings into review comments. Edit, preview and copy before sharing." />
    <ol className="stepper" aria-label="Comment workflow">
      {['Prepare draft', 'Select & edit', 'Preview', 'Publish (optional)'].map((label, index) => {
        const current = outcome || attempted ? 3 : preview ? 2 : draft ? 1 : 0
        return <li key={label} className={index < current ? 'done' : index === current ? 'current' : undefined} aria-current={index === current ? 'step' : undefined}><span aria-hidden="true">{index + 1}</span>{label}</li>
      })}
    </ol>
    <div className="panel prepare-panel"><div><button id="comment-prepare-button" className={draft ? 'button-secondary' : 'button-primary'} disabled={loading} onClick={() => void prepare()}>{loading ? attempted ? 'Publication in progress…' : 'Checking GitHub…' : draft ? 'Discard draft and prepare again' : 'Prepare GitHub Comments'}</button></div>
      <p className="input-help">Reads the current PR. Edits stay in this browser; reloading discards them.</p></div>
    {loading && <p role="status">{attempted ? 'Publishing selected comments. Do not repeat this action.' : 'Verifying saved findings and the current GitHub target…'}</p>}
    {error && <div className="panel pr-error" role="alert">{error}</div>}
    {draft && <>
      <section className="panel" aria-labelledby="comment-target-title"><h3 id="comment-target-title">Target: {draft.repository} #{draft.pr_number}</h3>
        {draft.head_sha && <p className="muted">Current head commit: <code className="comment-sha">{draft.head_sha}</code></p>}
        <aside className="notice notice--info"><strong>Original review revision unknown</strong><p>Verify applicability to the current change. Use a general comment when the location is uncertain.</p></aside>
        {draft.warnings.length > 0 && <details className="disclosure"><summary>Preparation notes</summary><ul>{draft.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></details>}
        <p className="input-help"><span className={`status-tag ${draft.publication_reason ? '' : 'status-tag--success'}`}>{draft.publication_reason ? 'Publishing off' : 'Publishing configured'}</span> {draft.publication_reason ?? 'Permissions and duplicate checks still run before posting.'}</p>
        {draft.excluded_count > 0 && <p role="status">{draft.excluded_count} suggestion(s) were withheld because their contents could not be safely prepared.</p>}
      </section>
      {edits.length === 0 ? <div className="panel">No saved findings are available to turn into comments.</div> : <>
        <section className="panel" aria-labelledby="general-comments-title"><h3 id="general-comments-title">General comments — no verified current location</h3>
          {edits.filter(e => !e.discarded && !e.location_id).map(card)}
          {!edits.some(e => !e.discarded && !e.location_id) && <p>No general suggestions remain.</p>}
        </section>
        <section className="panel" aria-labelledby="inline-comments-title"><h3 id="inline-comments-title">Inline comments — manually verified current targets</h3>
          {edits.filter(e => !e.discarded && e.location_id).map(card)}
          {!edits.some(e => !e.discarded && e.location_id) && <p>No inline targets selected. Locations are never guessed.</p>}
        </section>
        <div className="panel comment-actions sticky-actions"><span className="selection-count"><strong>{selected.length}</strong> selected · maximum 5 per preview/publication</span>
          <button className="button-secondary" disabled={selected.length === 0} onClick={() => void copyComments(selected.map(e => e.body).join('\n\n---\n\n'))}>Copy selected</button>
          <button className="button-primary" disabled={loading || attempted || selected.length === 0 || selected.length > 5 || selected.some(e => !e.body.trim() || e.location_id && !e.location_confirmed)} onClick={() => void showPreview()}>Preview selected comments</button>
        </div>
      </>}
    </>}
    {copy && <div className="panel" role="status"><p>{copy}</p><label htmlFor="comment-copy-text">Copyable text</label><textarea id="comment-copy-text" rows={6} readOnly value={copyText} /></div>}
    {preview && <section className="panel" aria-labelledby="publication-preview-title"><h3 id="publication-preview-title">Publication preview</h3>
      <p><strong>{preview.repository} #{preview.pr_number}</strong> · Commit <code className="comment-sha">{preview.head_sha}</code></p>
      <p className="input-help">These exact bodies include a finding marker for duplicate prevention. Editing or discarding a suggestion invalidates this preview.</p>
      {preview.comments.map(c => <article className="comment-card" key={c.finding_id}><h4>{c.location ? `${c.location.path} · ${c.location.side === 'LEFT' ? 'removed' : 'added'} line ${c.location.line}` : 'General PR comment — no inline location'}</h4><pre className="comment-preview-body">{c.body}</pre></article>)}
      <p>{preview.publication_reason ?? 'Publication is optional. These are individual comments, never an approval or submitted review.'}</p>
      <label className="comment-check"><input id="comment-publish-ack" type="checkbox" disabled={!preview.publication_enabled || loading || attempted} checked={acknowledged} onChange={e => setAcknowledged(e.target.checked)} /> I inspected the exact target, applicability and comment bodies and explicitly authorize posting these comments.</label>
      <label htmlFor="comment-publish-phrase">To confirm publication, type exactly: <code>{preview.confirmation_phrase}</code></label>
      <input id="comment-publish-phrase" value={confirmation} maxLength={300} disabled={!preview.publication_enabled || loading || attempted} onChange={e => setConfirmation(e.target.value)} autoComplete="off" />
      <button className="button-primary" disabled={!preview.publication_enabled || loading || attempted || !acknowledged || confirmation !== preview.confirmation_phrase} onClick={() => void publish()}>Publish selected comments</button>
      {attempted && <p className="notice notice--warning">Publication was requested once. Do not repeat it; inspect GitHub if any acknowledgement is missing.</p>}
    </section>}
    {outcome && <div className={`panel outcome outcome--${outcome.status === 'completed' ? 'success' : 'warning'}`} role="status"><h3>{outcome.status === 'completed' ? 'Comments posted' : 'Publication halted'}</h3><p>{outcome.message}</p>{outcome.failure_stage && <p>Stopped during: {outcome.failure_stage.replaceAll('_', ' ')}</p>}<p>{outcome.posted.length} confirmed · {outcome.unconfirmed} unconfirmed or unattempted. All {outcome.consumed} selected finding claims remain consumed.</p></div>}
  </section>
}
