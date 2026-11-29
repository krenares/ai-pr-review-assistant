import { isChangeMetrics } from './qualityMetrics'
import type { ChangeMetrics } from './qualityMetrics'
import { apiBaseUrl } from './config'
import { apiFetch } from './http'

export interface ChangedFile {
  filename: string
  status: string
  additions: number
  deletions: number
  patch: string | null
  patch_status: 'available' | 'unavailable' | 'truncated' | 'omitted'
}

export interface PullRequest {
  change_metrics?: ChangeMetrics
  repository: string
  number: number
  title: string
  description: string | null
  author: string
  state: 'open' | 'closed'
  source_branch: string
  target_branch: string
  changed_files: number
  additions: number
  deletions: number
  files: ChangedFile[]
  files_omitted: number
  incomplete: boolean
  warnings: string[]
}

export async function fetchPullRequest(url: string, signal: AbortSignal): Promise<PullRequest> {
  let response: Response
  try {
    response = await apiFetch(`${apiBaseUrl}/api/pull-requests/fetch?include_metrics=true`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
      signal,
    })
  } catch {
    throw new Error(signal.aborted
      ? 'The request took too long. Please try again.'
      : 'Could not reach the backend. Check that it is running and try again.')
  }
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null)
    const detail = typeof data === 'object' && data !== null && 'detail' in data
      ? data.detail : null
    throw new Error(typeof detail === 'string' ? detail : response.status === 422
      ? 'Enter a valid https://github.com/owner/repository/pull/number URL without a query or fragment.'
      : 'Could not retrieve the pull request. Please try again.')
  }
  const value = await response.json() as PullRequest
  if (value.change_metrics !== undefined && !isChangeMetrics(value.change_metrics)) {
    throw new Error('The backend returned invalid change metrics.')
  }
  return value
}
