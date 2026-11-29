import { apiBaseUrl } from './config'
import { apiFetch } from './http'
import { savedReviewPath } from './reviewHistory'

export interface ReviewFinding {
  file_path: string
  severity: 'Critical' | 'High' | 'Medium' | 'Low'
  category: 'Bug' | 'Security' | 'Performance' | 'Maintainability'
  title: string
  explanation: string
  recommended_fix: string
  diff_line: number | null
}

export interface SkippedFile { file_path: string; reason: string }

export interface AnalysisResponse {
  repository: string
  number: number
  summary: string
  findings: ReviewFinding[]
  model: string
  requested_model?: string | null
  usage: { input_tokens: number; output_tokens: number; total_tokens: number } | null
  coverage: {
    total_files: number
    analyzed_files: string[]
    skipped_files: SkippedFile[]
    files_not_retrieved: number
    diff_characters: number
    partial: boolean
    warnings: string[]
  }
  disclaimer: string
}

export class AnalysisRequestError extends Error {
  skippedFiles: SkippedFile[]

  constructor(message: string, skippedFiles: SkippedFile[] = []) {
    super(message)
    this.skippedFiles = skippedFiles
  }
}

export type ReviewProvider = 'openai' | 'claude' | 'gemini'

export async function analyzePullRequest(url: string, signal: AbortSignal, provider: ReviewProvider = 'openai', model?: string): Promise<{ review: AnalysisResponse; savedPath: string | null }> {
  if (model !== undefined && (typeof model !== 'string' || !/^[A-Za-z0-9._:-]{1,100}$/.test(model))) {
    throw new AnalysisRequestError('Select a valid compatible review model.')
  }
  let response: Response
  try {
    response = await apiFetch(`${apiBaseUrl}/api/reviews/analyze`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, provider, ...(model !== undefined ? { model } : {}) }), signal,
    })
  } catch {
    throw new AnalysisRequestError(signal.aborted
      ? 'Analysis took too long. A cancelled request may still be processed by the provider; avoid immediately repeating it.'
      : 'Could not reach the backend. Pull request exploration remains available.')
  }
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null)
    const detail = typeof data === 'object' && data !== null && 'detail' in data ? data.detail : null
    if (typeof detail === 'string') throw new AnalysisRequestError(detail)
    if (typeof detail === 'object' && detail !== null && 'message' in detail && typeof detail.message === 'string') {
      const skipped = 'skipped_files' in detail && Array.isArray(detail.skipped_files)
        ? detail.skipped_files.filter((item): item is SkippedFile => typeof item === 'object' && item !== null
          && typeof item.file_path === 'string' && typeof item.reason === 'string') : []
      throw new AnalysisRequestError(detail.message, skipped)
    }
    throw new AnalysisRequestError(response.status === 422 ? 'Enter a valid public GitHub PR URL.' : 'Analysis is unavailable. Please try later.')
  }
  try {
    return { review: await response.json() as AnalysisResponse, savedPath: savedReviewPath(response.headers.get('Location')) }
  } catch {
    throw new AnalysisRequestError('The backend returned an invalid analysis response.')
  }
}
