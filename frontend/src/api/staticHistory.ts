import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { HistoryRequestError } from './reviewHistory'
import type { RevisionSide, StaticDisplayFile, StaticDisplayFinding, StaticDisplayResult } from './staticAnalysis'

export interface StaticRunSummary extends Omit<StaticDisplayResult, 'scan_id' | 'repository' | 'findings' | 'baseline_findings' | 'files' | 'warnings' | 'disclaimer'> {
  id: string
  pr_url: string
  repository_owner: string
  repository_name: string
  created_at: string
}
export interface StaticRunListItem extends StaticRunSummary { finding_count: number; baseline_finding_count: number }
export interface StaticRunPage { items: StaticRunListItem[]; total: number; limit: number; offset: number }
export interface StoredStaticFinding extends Omit<StaticDisplayFinding, 'severity'> {
  id: string
  revision_side: RevisionSide
  normalized_severity: StaticDisplayFinding['severity']
}
export interface StoredStaticFile extends StaticDisplayFile { id: string }
export interface StoredStaticRun extends StaticRunSummary {
  warnings: string[]
  disclaimer: string
  findings: StoredStaticFinding[]
  files: StoredStaticFile[]
}

export const isStaticScanId = (v: unknown): v is string => typeof v === 'string'
  && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(v)
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): v is string => typeof v === 'string'
const optionalText = (v: unknown) => v === null || text(v)
const count = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const positive = (v: unknown): v is number => count(v) && v > 0
const date = (v: unknown) => text(v) && Number.isFinite(Date.parse(v))
const sha = (v: unknown) => text(v) && /^[a-f0-9]{40}$/.test(v)
const hash = (v: unknown) => text(v) && /^[a-f0-9]{64}$/.test(v)

function summary(v: unknown): v is StaticRunSummary {
  return record(v) && isStaticScanId(v.id)
    && ['pr_url', 'repository_owner', 'repository_name', 'head_repository', 'engine', 'engine_version', 'rules_version'].every(k => text(v[k]) && v[k].length > 0)
    && positive(v.pr_number) && sha(v.head_sha) && sha(v.base_sha)
    && (v.baseline_status === 'available' ? sha(v.baseline_sha) : v.baseline_status === 'unavailable' && v.baseline_sha === null)
    && hash(v.rules_sha256) && ['completed', 'partial', 'unavailable'].includes(v.status as string)
    && (v.duration_ms === null || count(v.duration_ms)) && date(v.created_at)
    && (v.started_at === null || date(v.started_at)) && (v.completed_at === null || date(v.completed_at))
    && count(v.changed_files) && count(v.files_not_retrieved) && v.files_not_retrieved <= v.changed_files
}
function finding(v: unknown, run: StaticRunSummary): v is StoredStaticFinding {
  return record(v) && isStaticScanId(v.id)
    && ['file_path', 'rule_id', 'message'].every(k => text(v[k]) && v[k].length > 0)
    && ['head', 'baseline'].includes(v.revision_side as string) && sha(v.analysis_revision)
    && v.analysis_revision === (v.revision_side === 'head' ? run.head_sha : run.baseline_sha)
    && positive(v.start_line) && positive(v.end_line) && v.end_line >= v.start_line
    && positive(v.start_column) && positive(v.end_column)
    && (v.original_severity === null || ['INFO', 'WARNING', 'ERROR'].includes(v.original_severity as string))
    && (v.normalized_severity === null || ['Critical', 'High', 'Medium', 'Low'].includes(v.normalized_severity as string))
    && ['complete_file', 'parser_or_rule_errors'].includes(v.coverage_status as string) && v.attribution === 'not_assessed'
}
function file(v: unknown, run: StaticRunSummary): v is StoredStaticFile {
  return record(v) && isStaticScanId(v.id) && text(v.file_path) && v.file_path.length > 0
    && optionalText(v.previous_path) && optionalText(v.language) && text(v.change_status)
    && ['head', 'baseline'].includes(v.revision_side as string)
    && v.analysis_revision === (v.revision_side === 'head' ? run.head_sha : run.baseline_sha)
    && ['analyzed', 'skipped', 'not_present', 'error'].includes(v.status as string)
    && optionalText(v.reason) && (v.content_sha256 === null || hash(v.content_sha256))
    && (v.status !== 'analyzed' || v.analysis_revision !== null && v.reason === null)
}

async function read(path: string, signal: AbortSignal): Promise<unknown> {
  try {
    const response = await apiFetch(`${apiBaseUrl}${path}`, { method: 'GET', headers: { Accept: 'application/json' },
      redirect: 'error', signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]) })
    if (!response.ok) throw new HistoryRequestError(response.status === 404 ? 'This saved static scan could not be found.'
      : 'Saved static scans are unavailable. Check that FastAPI and PostgreSQL are running, then try again.', response.status)
    return await response.json()
  } catch (error) {
    if (error instanceof HistoryRequestError) throw error
    throw new HistoryRequestError('Could not load saved static scans. The request failed or timed out. Please try again.')
  }
}

export async function fetchStaticHistory(offset: number, signal: AbortSignal, limit = 10): Promise<StaticRunPage> {
  if (!count(offset) || offset > 100000 || !positive(limit) || limit > 100) throw new HistoryRequestError('Invalid static history pagination.')
  const value = await read(`/api/static-analyses?limit=${limit}&offset=${offset}`, signal)
  if (!record(value) || !Array.isArray(value.items)
    || !value.items.every(v => summary(v) && record(v) && count(v.finding_count) && count(v.baseline_finding_count))
    || !count(value.total) || value.limit !== limit || value.offset !== offset || value.items.length > limit) {
    throw new HistoryRequestError('The backend returned an unexpected static history response.')
  }
  return value as unknown as StaticRunPage
}

export function isStoredStaticRun(value: unknown): value is StoredStaticRun {
  return summary(value) && record(value)
    && Array.isArray(value.findings) && value.findings.every(v => finding(v, value as unknown as StaticRunSummary))
    && Array.isArray(value.files) && value.files.every(v => file(v, value as unknown as StaticRunSummary))
    && Array.isArray(value.warnings) && value.warnings.every(text) && text(value.disclaimer)
}

export async function fetchSavedStaticScan(id: string, signal: AbortSignal): Promise<StoredStaticRun> {
  if (!isStaticScanId(id)) throw new HistoryRequestError('This saved scan address is invalid.', 404)
  const value = await read(`/api/static-analyses/${id}`, signal)
  if (!isStoredStaticRun(value) || value.id.toLowerCase() !== id.toLowerCase()) {
    throw new HistoryRequestError('The backend returned an unexpected saved static scan response.')
  }
  return value as unknown as StoredStaticRun
}

// A presentation mapping, not a fabricated API response. Preserve nullable severities and both revisions.
export function staticScanDisplay(run: StoredStaticRun): StaticDisplayResult {
  const mapFinding = (f: StoredStaticFinding): StaticDisplayFinding => ({ ...f, severity: f.normalized_severity })
  return { ...run, scan_id: run.id, repository: `${run.repository_owner}/${run.repository_name}`,
    findings: run.findings.filter(f => f.revision_side === 'head').map(mapFinding),
    baseline_findings: run.findings.filter(f => f.revision_side === 'baseline').map(mapFinding) }
}
