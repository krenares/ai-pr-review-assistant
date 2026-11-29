import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { comparisonQuery } from './comparison'

export type RevisionSide = 'head' | 'baseline'
export interface StaticFinding {
  file_path: string
  rule_id: string
  severity: 'High' | 'Medium' | 'Low'
  original_severity: 'INFO' | 'WARNING' | 'ERROR' | null
  message: string
  start_line: number
  end_line: number
  start_column: number
  end_column: number
  analysis_revision: string
  coverage_status: 'complete_file' | 'parser_or_rule_errors'
  attribution: 'not_assessed'
}
export interface StaticFileCoverage {
  file_path: string
  previous_path: string | null
  change_status: string
  language: 'Python' | 'JavaScript' | 'TypeScript' | 'Java' | 'C#' | null
  revision_side: RevisionSide
  analysis_revision: string | null
  status: 'analyzed' | 'skipped' | 'not_present' | 'error'
  reason: string | null
  content_sha256: string | null
}
export interface StaticAnalysisResult {
  scan_id: string
  duration_ms: number | null
  started_at: string | null
  completed_at: string | null
  repository: string
  pr_number: number
  head_repository: string
  head_sha: string
  base_sha: string
  baseline_sha: string | null
  baseline_status: 'available' | 'unavailable'
  engine: 'Semgrep CE'
  engine_version: string
  rules_version: string
  rules_sha256: string
  status: 'completed' | 'partial' | 'unavailable'
  changed_files: number
  files_not_retrieved: number
  files: StaticFileCoverage[]
  findings: StaticFinding[]
  baseline_findings: StaticFinding[]
  warnings: string[]
  disclaimer: string
}

// Saved scans permit unavailable normalized severity and future analyzer/language names.
export type StaticDisplayFinding = Omit<StaticFinding, 'severity'> & { severity: 'Critical' | 'High' | 'Medium' | 'Low' | null }
export type StaticDisplayFile = Omit<StaticFileCoverage, 'language'> & { language: string | null }
export type StaticDisplayResult = Omit<StaticAnalysisResult, 'engine' | 'findings' | 'baseline_findings' | 'files'> & {
  engine: string
  findings: StaticDisplayFinding[]
  baseline_findings: StaticDisplayFinding[]
  files: StaticDisplayFile[]
}

export class StaticAnalysisError extends Error {}

export function staticAnalysisInput(repository: string, prNumber: string) {
  try { return comparisonQuery(repository, prNumber) } catch (error) {
    throw new StaticAnalysisError(error instanceof Error ? error.message : 'Check the repository and PR number.')
  }
}

const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): v is string => typeof v === 'string'
const count = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const positive = (v: unknown): v is number => count(v) && v > 0
const optionalText = (v: unknown) => v === null || text(v)
const sha = (v: unknown): v is string => text(v) && /^[a-f0-9]{40}$/.test(v)
const hash = (v: unknown) => text(v) && /^[a-f0-9]{64}$/.test(v)
const timestamp = (v: unknown) => v === null || text(v) && Number.isFinite(Date.parse(v))

function finding(v: unknown, revision: string | null): v is StaticFinding {
  return record(v) && ['file_path', 'rule_id', 'message'].every(k => text(v[k]) && v[k].length > 0)
    && ['High', 'Medium', 'Low'].includes(v.severity as string)
    && (v.original_severity === null || ['INFO', 'WARNING', 'ERROR'].includes(v.original_severity as string))
    && positive(v.start_line) && positive(v.end_line) && v.end_line >= v.start_line
    && positive(v.start_column) && positive(v.end_column)
    && sha(v.analysis_revision) && v.analysis_revision === revision
    && ['complete_file', 'parser_or_rule_errors'].includes(v.coverage_status as string)
    && v.attribution === 'not_assessed'
}

function file(v: unknown, head: string, baseline: string | null): v is StaticFileCoverage {
  return record(v) && text(v.file_path) && v.file_path.length > 0 && optionalText(v.previous_path)
    && text(v.change_status) && (v.language === null || ['Python', 'JavaScript', 'TypeScript', 'Java', 'C#'].includes(v.language as string))
    && ['head', 'baseline'].includes(v.revision_side as string)
    && v.analysis_revision === (v.revision_side === 'head' ? head : baseline)
    && ['analyzed', 'skipped', 'not_present', 'error'].includes(v.status as string)
    && optionalText(v.reason) && (v.content_sha256 === null || hash(v.content_sha256))
    && (v.status !== 'analyzed' || v.analysis_revision !== null && v.reason === null)
}

function validResult(v: unknown): v is StaticAnalysisResult {
  return record(v) && text(v.scan_id) && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(v.scan_id)
    && (v.duration_ms === null || count(v.duration_ms)) && timestamp(v.started_at) && timestamp(v.completed_at)
    && text(v.repository) && positive(v.pr_number) && text(v.head_repository)
    && sha(v.head_sha) && sha(v.base_sha) && (v.baseline_sha === null || sha(v.baseline_sha))
    && (v.baseline_status === 'available' ? sha(v.baseline_sha) : v.baseline_status === 'unavailable' && v.baseline_sha === null)
    && v.engine === 'Semgrep CE' && text(v.engine_version) && text(v.rules_version) && hash(v.rules_sha256)
    && ['completed', 'partial', 'unavailable'].includes(v.status as string)
    && count(v.changed_files) && count(v.files_not_retrieved) && v.files_not_retrieved <= v.changed_files
    && Array.isArray(v.findings) && v.findings.every(f => finding(f, v.head_sha as string))
    && Array.isArray(v.baseline_findings) && v.baseline_findings.every(f => finding(f, v.baseline_sha as string | null))
    && Array.isArray(v.files) && v.files.every(f => file(f, v.head_sha as string, v.baseline_sha as string | null))
    && Array.isArray(v.warnings) && v.warnings.every(text) && text(v.disclaimer)
}

const serverErrors: Record<number, string> = {
  404: 'The public pull request or source could not be found. Check the repository and PR number.',
  409: 'The pull request changed during retrieval. Wait and explicitly start a new scan when ready.',
  422: 'The request or source exceeded supported validation or retrieval limits.',
  429: 'A scan is busy or GitHub is rate limited. Wait before starting another scan.',
  502: 'GitHub retrieval or the static analyzer returned an invalid result.',
  503: 'Static analysis or its database storage is unavailable. A completed scan might not have been saved.',
  504: 'Static analysis exceeded a server deadline. No automatic retry was made.',
}

export async function runStaticAnalysis(repository: string, prNumber: string, signal: AbortSignal): Promise<StaticAnalysisResult> {
  const query = staticAnalysisInput(repository, prNumber)
  try {
    const response = await apiFetch(`${apiBaseUrl}/api/static-analyses`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ url: `https://github.com/${query.repository}/pull/${query.pr_number}` }),
      signal: AbortSignal.any([signal, AbortSignal.timeout(135_000)]), redirect: 'error',
    })
    if (!response.ok) throw new StaticAnalysisError(serverErrors[response.status] || 'Static analysis could not be completed. No automatic retry was made.')
    const value: unknown = await response.json()
    if (!validResult(value) || value.repository.toLowerCase() !== query.repository || value.pr_number !== query.pr_number) {
      throw new StaticAnalysisError('The backend returned an unexpected static-analysis response. Avoid immediately rerunning the scan; it may have been saved.')
    }
    return value
  } catch (error) {
    if (error instanceof StaticAnalysisError) throw error
    throw new StaticAnalysisError('The scan request failed or timed out. The backend may still finish and save this scan. Avoid immediately rerunning it.')
  }
}
