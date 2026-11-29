import { apiBaseUrl } from './config'
import { apiFetch } from './http'
export interface CommentLocation { id: string; path: string; line: number; side: 'LEFT' | 'RIGHT'; text: string }
export interface CommentCandidate { finding_id: string; body: string; file_path: string; historical_line: number | null; eligible_location_ids: string[] }
export interface PreparedComments { draft_id: string | null; repository: string; pr_number: number; review_id: string; head_sha: string | null; base_sha: string | null; original_revision: 'unknown'; entries: CommentCandidate[]; locations: CommentLocation[]; warnings: string[]; excluded_count: number; publication_enabled: boolean; publication_reason: string | null; expires_at: string | null }
export interface CommentSelection { finding_id: string; body: string; location_id: string | null; location_confirmed: boolean }
export interface CommentPreview { preview_id: string; repository: string; pr_number: number; head_sha: string; comments: { finding_id: string; body: string; location: Pick<CommentLocation, 'path' | 'line' | 'side'> | null }[]; confirmation_token: string; confirmation_phrase: string; publication_enabled: boolean; publication_reason: string | null; expires_at: string }
export interface CommentPublication { failure_stage?: 'pre_dispatch_checks' | 'posting_comment' | 'post_write_revision_check' | null; status: 'completed' | 'halted_delivery_may_be_uncertain'; posted: { finding_id: string; status: 'posted'; github_comment_id: number }[]; consumed: number; unconfirmed: number; message: string }
export class CommentRequestError extends Error {}
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const hash = (v: unknown, n = 40): v is string => typeof v === 'string' && new RegExp(`^[0-9a-f]{${n}}$`).test(v)
const object = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const text = (v: unknown): v is string => typeof v === 'string'
const integer = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const target = (v: Record<string, unknown>) => text(v.repository) && /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(v.repository) && integer(v.pr_number) && v.pr_number > 0
function prepared(v: unknown): v is PreparedComments {
  return object(v) && target(v) && text(v.review_id) && uuid.test(v.review_id) && (v.draft_id === null || hash(v.draft_id, 32))
    && (v.head_sha === null || hash(v.head_sha)) && (v.base_sha === null || hash(v.base_sha)) && v.original_revision === 'unknown'
    && Array.isArray(v.entries) && v.entries.length <= 20 && v.entries.every(e => object(e) && text(e.finding_id) && uuid.test(e.finding_id) && text(e.body) && text(e.file_path) && (e.historical_line === null || integer(e.historical_line)) && Array.isArray(e.eligible_location_ids) && e.eligible_location_ids.every(x => hash(x, 64)))
    && Array.isArray(v.locations) && v.locations.length <= 1000 && v.locations.every(l => object(l) && hash(l.id, 64) && text(l.path) && integer(l.line) && l.line > 0 && ['LEFT', 'RIGHT'].includes(l.side as string) && text(l.text))
    && Array.isArray(v.warnings) && v.warnings.every(text) && integer(v.excluded_count) && typeof v.publication_enabled === 'boolean' && (v.publication_reason === null || text(v.publication_reason))
}
function preview(v: unknown): v is CommentPreview {
  return object(v) && target(v) && hash(v.preview_id, 32) && hash(v.head_sha) && hash(v.confirmation_token, 64) && text(v.confirmation_phrase) && typeof v.publication_enabled === 'boolean'
    && (v.publication_reason === null || text(v.publication_reason)) && text(v.expires_at)
    && Array.isArray(v.comments) && v.comments.length > 0 && v.comments.length <= 5 && v.comments.every(c => object(c) && text(c.finding_id) && uuid.test(c.finding_id) && text(c.body) && (c.location === null || object(c.location) && text(c.location.path) && integer(c.location.line) && c.location.line > 0 && ['LEFT', 'RIGHT'].includes(c.location.side as string)))
}
async function post(id: string, action: string, data: unknown, signal: AbortSignal, token?: string): Promise<unknown> {
  if (!uuid.test(id)) throw new CommentRequestError('Invalid saved review ID.')
  try {
    const response = await apiFetch(`${apiBaseUrl}/api/reviews/${id}/github-comments/${action}`, { method: 'POST', headers: { 'Content-Type': 'application/json', ...(token ? { 'X-GitHub-Comment-Confirmation': token } : {}) }, body: JSON.stringify(data), signal, redirect: 'error', credentials: 'omit' })
    if (!response.ok) {
      let message = 'Comment request failed. No automatic retry was made.'
      try { const error = await response.json(); if (typeof error.detail === 'string' && error.detail.length <= 500) message = error.detail } catch { /* never display raw response bodies */ }
      throw new CommentRequestError(message)
    }
    return await response.json()
  } catch (error) {
    if (error instanceof CommentRequestError) throw error
    throw new CommentRequestError('Comment request failed or timed out. If publication was attempted, inspect GitHub before any manual action. No automatic retry was made.')
  }
}
export async function prepareComments(id: string, signal: AbortSignal): Promise<PreparedComments> {
  const value = await post(id, 'prepare', {}, signal)
  if (!prepared(value) || value.review_id !== id || new Set(value.entries.map(e => e.finding_id)).size !== value.entries.length || new Set(value.locations.map(l => l.id)).size !== value.locations.length || value.entries.some(e => e.eligible_location_ids.some(key => !value.locations.some(l => l.id === key))) || value.entries.length > 0 && (!value.draft_id || !value.head_sha || !value.base_sha)) throw new CommentRequestError('The server returned an invalid comment draft.')
  return value
}
export async function previewComments(id: string, draft: string, selections: CommentSelection[], signal: AbortSignal): Promise<CommentPreview> {
  if (!hash(draft, 32) || selections.length === 0 || selections.length > 5) throw new CommentRequestError('Select between one and five comments.')
  const value = await post(id, 'preview', { draft_id: draft, selections }, signal)
  if (!preview(value) || value.confirmation_phrase !== `Post ${value.comments.length} comment${value.comments.length === 1 ? '' : 's'} to ${value.repository}#${value.pr_number} at ${value.head_sha}` || JSON.stringify(value.comments.map(c => c.finding_id)) !== JSON.stringify(selections.map(c => c.finding_id))) throw new CommentRequestError('The server returned an invalid comment preview.')
  return value
}
export async function publishComments(id: string, value: CommentPreview, confirmation: string, acknowledged: boolean, signal: AbortSignal): Promise<CommentPublication> {
  if (!value.publication_enabled || !acknowledged || confirmation !== value.confirmation_phrase) throw new CommentRequestError('Explicit confirmation and enabled server publication are required.')
  const result = await post(id, 'publish', { preview_id: value.preview_id, confirmation, acknowledged }, signal, value.confirmation_token)
  if (!object(result) || !['completed', 'halted_delivery_may_be_uncertain'].includes(result.status as string) || !Array.isArray(result.posted) || !result.posted.every(x => object(x) && text(x.finding_id) && uuid.test(x.finding_id) && x.status === 'posted' && integer(x.github_comment_id) && x.github_comment_id > 0) || !integer(result.consumed) || !integer(result.unconfirmed) || result.posted.length + result.unconfirmed !== result.consumed || !text(result.message)) throw new CommentRequestError('Publication acknowledgement is uncertain. Inspect GitHub; do not retry.')
  return result as unknown as CommentPublication
}
