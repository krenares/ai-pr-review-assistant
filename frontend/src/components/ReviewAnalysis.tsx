import { previewReview } from '../api/reviewEstimate'
import type { ReviewEstimate } from '../api/reviewEstimate'
import type { Policy } from '../api/allowances'
import ReservationPreview from './ReservationPreview'
import FindingCard from './FindingCard'
import FindingLocation from './FindingLocation'
import FindingSummary from './FindingSummary'
import { sortBySeverity } from './ReviewStatus'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { AnalysisRequestError, analyzePullRequest } from '../api/reviews'
import type { AnalysisResponse, ReviewProvider } from '../api/reviews'
import { fetchModelCatalog } from '../api/models'
import type { ModelCatalog, ModelOption } from '../api/models'
import ModelIdentity from './ModelIdentity'
import { fetchAnalysisReadiness, readinessMessage } from '../api/readiness'
import useHistoryResource from '../hooks/useHistoryResource'

// Fallback IDs remain available to diagnostics, but not to the review dropdown.
const isSelectableModel = (item: ModelOption) => item.selectable && item.availability === 'listed' && item.compatibility === 'supported'

export default function ReviewAnalysis({ url,policy,onReviewAttempted }: { url: string;policy?:Policy;onReviewAttempted?:()=>void }) {
  const permittedProviders=policy?.providers.join(',')
  const accountAllowed=!policy || policy.ai_enabled && policy.providers.length>0
  const [provider, setProvider] = useState<ReviewProvider>((policy?.providers[0] as ReviewProvider) || 'openai')
  const [estimate,setEstimate]=useState<ReviewEstimate|null>(null),[estimateFor,setEstimateFor]=useState('')
  const [estimating,setEstimating]=useState(false),[estimateError,setEstimateError]=useState(''),[expired,setExpired]=useState(false)
  const estimateRequest=useRef<AbortController|null>(null)
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null)
  const [model, setModel] = useState('')
  const [catalogLoading, setCatalogLoading] = useState(true)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [catalogVersion, setCatalogVersion] = useState(0)
  const loadReadiness = useCallback((signal: AbortSignal) => fetchAnalysisReadiness(signal), [])
  const { state: readiness, refresh: refreshReadiness } = useHistoryResource(provider, loadReadiness)
  const selectedReadiness = readiness.status === 'ready' ? readiness.data.providers.find(item => item.provider === provider) : undefined
  const currentCatalog = catalog?.provider === provider ? catalog : null
  const statusLabels = { supported: 'Supported for code review', requires_adapter: 'Requires adapter', incompatible: 'Incompatible', unknown: 'Availability / compatibility unknown' }
  const selectableModels = currentCatalog?.models.filter(isSelectableModel) ?? []
  const modelReady = selectableModels.some(item => item.id === model)
  const providerName = provider === 'gemini' ? 'Google Gemini' : provider === 'claude' ? 'Claude' : 'OpenAI'
  const [review, setReview] = useState<AnalysisResponse | null>(null)
  const [savedPath, setSavedPath] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<AnalysisRequestError | null>(null)
  const controller = useRef<AbortController | null>(null)
  const inFlight = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; controller.current?.abort() }
  }, [])

  useEffect(() => {
    const request = new AbortController()
    let active = true
    setCatalog(null); setModel(''); setCatalogLoading(true); setCatalogError(null)
    if(!accountAllowed || policy && !policy.providers.includes(provider)){setCatalogLoading(false);setCatalogError('AI reviews are not permitted for this account and provider. Contact your administrator.');return}
    void fetchModelCatalog(provider, request.signal).then(value => {
      if (active) {
        const available = value.models.filter(isSelectableModel)
        const preferred = available.find(item => item.id === value.default_model) ?? available[0]
        setCatalog(value); setModel(preferred?.id ?? '')
      }
    }).catch(failure => {
      if (active) setCatalogError(failure instanceof Error ? failure.message : 'Could not load models.')
    }).finally(() => { if (active) setCatalogLoading(false) })
    return () => { active = false; request.abort() }
  }, [provider, catalogVersion, permittedProviders, accountAllowed])

  const scopeKey=JSON.stringify([url,provider,model,policy?.input_tokens,policy?.output_tokens,policy?.monthly_usd,policy?.monthly_reviews,permittedProviders,accountAllowed])
  useEffect(()=>{
    estimateRequest.current?.abort();setEstimate(null);setEstimateError('');setEstimating(false);setExpired(false)
  },[scopeKey])
  useEffect(()=>{
    if(!estimate)return
    const timer=window.setTimeout(()=>setExpired(true),Math.max(0,Date.parse(estimate.valid_until)-Date.now()))
    return()=>window.clearTimeout(timer)
  },[estimate])
  useEffect(()=>()=>estimateRequest.current?.abort(),[])
  useEffect(()=>{
    if(policy && !policy.providers.includes(provider) && policy.providers[0]){setProvider(policy.providers[0] as ReviewProvider);setModel('');setCatalog(null)}
  },[permittedProviders,provider])
  // Derived at render time too: a preview that arrives already expired (or outlives a sleeping tab's
  // timer) must show the warning, not only after the expiry timer fires.
  const previewExpired=estimate!==null&&(expired||Date.parse(estimate.valid_until)<=Date.now())
  const previewValid=estimate!==null&&estimateFor===scopeKey&&!previewExpired
    &&estimate.provider===provider&&estimate.model===model&&estimate.quota_sufficient&&estimate.blocking_reasons.length===0
  async function preview(){
    if(!accountAllowed||!modelReady||loading||estimating)return
    const request=new AbortController();estimateRequest.current?.abort();estimateRequest.current=request
    setEstimating(true);setEstimateError('');setEstimate(null);setExpired(false)
    try{const value=await previewReview(url,provider,model,request.signal);if(!request.signal.aborted){setEstimate(value);setEstimateFor(scopeKey)}}
    catch(failure){if(!request.signal.aborted)setEstimateError(failure instanceof Error?failure.message:'Reservation preview unavailable.')}
    finally{if(!request.signal.aborted)setEstimating(false)}
  }
  const canAnalyze = !loading && review === null && modelReady && !catalogLoading && !catalogError
    && accountAllowed && previewValid && currentCatalog?.status !== 'missing_credentials' && selectedReadiness?.can_initiate === true

  async function analyze() {
    if (!canAnalyze || inFlight.current) return
    if(!estimate || Date.parse(estimate.valid_until)<=Date.now()){setExpired(true);return}
    inFlight.current=true
    const request = new AbortController()
    controller.current = request
    const timeout = window.setTimeout(() => request.abort(), 120_000)
    setLoading(true)
    setError(null)
    try {
      const result = await analyzePullRequest(url, request.signal, provider, model)
      if (mounted.current) { setReview(result.review); setSavedPath(result.savedPath) }
    } catch (failure) {
      if (mounted.current) setError(failure instanceof AnalysisRequestError
        ? failure : new AnalysisRequestError('Analysis could not be completed.'))
    } finally {
      window.clearTimeout(timeout)
      inFlight.current=false
      if (mounted.current) { setLoading(false); refreshReadiness(); setEstimate(null); onReviewAttempted?.() }
    }
  }

  const readinessLabel = readiness.status === 'loading' ? 'checking…' : readiness.status === 'error' ? 'unknown' : selectedReadiness?.status.replace('_', ' ') ?? 'unknown'
  const readinessTone = readiness.status === 'error' ? 'danger' : selectedReadiness?.can_initiate ? 'success' : readiness.status === 'loading' ? 'neutral' : 'warning'

  return (
    <section className="ai-analysis" aria-labelledby="ai-analysis-title">
      <div className="section-heading"><h4 id="ai-analysis-title">Provider & model</h4>
        <span className={`status-tag status-tag--${readinessTone}`}>Availability: {readinessLabel}</span></div>
      <p className="input-help">Choose one provider and model. Reviews run only on request; API charges may apply.</p>
      <div className="review-controls">
        <div className="field"><label className="provider-label" htmlFor="review-provider">AI provider</label>
          <select id="review-provider" className="provider-select" value={provider} disabled={loading || review !== null}
            onChange={event => { setProvider(event.target.value as ReviewProvider); setModel(''); setCatalog(null); setError(null) }}>
            <option value="openai" disabled={!!policy&&!policy.providers.includes('openai')}>OpenAI</option><option value="claude" disabled={!!policy&&!policy.providers.includes('claude')}>Claude (Anthropic)</option><option value="gemini" disabled={!!policy&&!policy.providers.includes('gemini')}>Google Gemini</option>
          </select></div>
        <div className="field">{selectableModels.length > 0 ? <><label className="provider-label" htmlFor="review-model">Review model</label>
          <select id="review-model" className="provider-select model-select" value={model}
            disabled={catalogLoading || loading || review !== null || !currentCatalog} aria-describedby="review-model-help"
            onChange={event => { setModel(event.target.value); setError(null) }}>
            {[
              { label: 'Recommended for code review', models: selectableModels.filter(item => item.recommended) },
              { label: 'Other supported models', models: selectableModels.filter(item => !item.recommended) },
            ].filter(group => group.models.length > 0).map(group => <optgroup key={group.label} label={group.label}>
              {group.models.map(item => <option key={item.id} value={item.id}>
                {item.id}{item.is_default ? ' (default)' : ''}
              </option>)}
            </optgroup>)}
          </select></> : <><span className="provider-label">Review model</span><p className="input-help field-status" role="status">{catalogLoading
            ? 'Loading compatible models…'
            : 'No selectable, verified models are currently available for this provider. Reload the catalog or choose another provider.'}</p></>}
          <p className="input-help" id="review-model-help">{catalogLoading ? 'Loading available models…' : 'Only supported, selectable models are shown.'}</p></div>
      </div>
      {catalogError && <p className="pr-error" role="alert">{catalogError}</p>}
      <div className="analysis-readiness" id="analysis-readiness" role={readiness.status === 'error' ? 'alert' : 'status'}>
        <p>{readiness.status === 'loading' ? 'Checking local safeguards; analysis is blocked until readiness is known.'
          : readiness.status === 'error' ? readiness.error.message
          : selectedReadiness ? readinessMessage(selectedReadiness) : 'Readiness is unknown. Refresh before analyzing.'}</p>
        {!catalogLoading && (!modelReady || catalogError) && <p>Select a supported, available model from a successfully loaded catalog before analyzing.</p>}
      </div>
      <div className="reservation-section">
        <div className="action-row"><button type="button" className="button-secondary estimate-button" disabled={!accountAllowed||!modelReady||loading||estimating||review!==null} onClick={()=>void preview()}>{estimating?'Calculating…':estimate?'Refresh reservation preview':'Preview reservation'}</button>
          <span className="input-help">Read-only estimate. No AI call or allowance consumed.</span></div>
        {estimating&&<p role="status">Checking the current PR scope, pricing and allowance…</p>}
        {estimateError&&<p role="alert" className="pr-error">{estimateError}</p>}
        {estimate&&<ReservationPreview data={estimate} expired={previewExpired}/>}
        {!estimate&&!estimating&&!estimateError&&<p className="input-help">Preview the required reservation before analyzing. The provider may remain disabled.</p>}
      </div>
      <div className="action-row">
        <button aria-describedby="analysis-readiness" className="button-primary analysis-button" type="button" onClick={() => void analyze()}
          disabled={!canAnalyze}>
          {loading ? `Analyzing with ${providerName}…` : `Analyze with ${providerName}`}
        </button>
        <button className="button-secondary" type="button" disabled={loading || readiness.status === 'loading'} onClick={refreshReadiness}>Refresh readiness</button>
        <button className="button-secondary" type="button" disabled={catalogLoading || loading || review !== null}
          onClick={() => setCatalogVersion(value => value + 1)}>Reload model catalog</button>
      </div>
      <details className="disclosure advanced-details"><summary>Advanced details</summary><div className="disclosure-row">
        {currentCatalog && <details className="disclosure model-catalog-details">
          <summary>Model catalog: {currentCatalog.discovered_count} discovered · {currentCatalog.hidden_count} hidden by policy · {currentCatalog.models.filter(item => item.selectable).length} selectable</summary>
          <p className="input-help">{currentCatalog.message}</p><p className="input-help">{currentCatalog.discovery_complete === true ? 'Provider listing completed.' : 'Model availability is not fully verified.'} {currentCatalog.pages_fetched} page(s) retrieved. Obsolete models and incompatible modalities are hidden. Recommendations describe this app’s supported workflow, not benchmark superiority or confirmed account access.</p>
          {currentCatalog.omitted_invalid_ids > 0 && <p className="pr-warning">{currentCatalog.omitted_invalid_ids} unsafe or malformed model identifier(s) were withheld.</p>}
          <ul>{currentCatalog.models.map(item => <li key={item.id}><code>{item.id}</code> — {statusLabels[item.compatibility]} ({item.availability}). {item.reason}</li>)}</ul>
        </details>}
        <details className="disclosure"><summary>What the availability check covers</summary><p className="input-help">Model listings do not establish generation readiness. Authentication, billing, quota, model access, PR eligibility and review storage have not been verified by this check. The backend rechecks prerequisites when you submit.</p></details>
      </div></details>
      {loading && <p role="status" className="muted">Reviewing changed code. Please wait; repeated requests are limited.</p>}
      {error && <div className="pr-error" role="alert"><p>{error.message}</p>
        {error.skippedFiles.length > 0 && <ul>{error.skippedFiles.map((file) => <li key={file.file_path}><code>{file.file_path}</code>: {file.reason}</li>)}</ul>}
      </div>}
      {review && <div className="analysis-result">
        <FindingSummary findings={review.findings} partial={review.coverage.partial} coverage={review.coverage.total_files > 0 && new Set(review.coverage.analyzed_files).size === review.coverage.total_files && review.coverage.skipped_files.length === 0 && review.coverage.files_not_retrieved === 0 && review.coverage.warnings.length === 0 ? 'complete' : 'unknown'} />
        <h4>Review summary</h4>
        <p className="analysis-summary">{review.summary}</p>
        <p className="meta-line">{providerName} · <ModelIdentity actual={review.model} requested={review.requested_model} /> · {review.coverage.analyzed_files.length} of {review.coverage.total_files} files analyzed · {review.coverage.diff_characters.toLocaleString()} diff characters</p>
        {review.usage && <p className="meta-line">Tokens — input: {review.usage.input_tokens.toLocaleString()} · output: {review.usage.output_tokens.toLocaleString()} · total: {review.usage.total_tokens.toLocaleString()}</p>}
        <details className={review.coverage.partial ? 'disclosure disclosure--warning' : 'disclosure'}>
          <summary>{review.coverage.partial ? 'Partial PR analysis' : 'Analysis scope'}</summary>
          <p>Only supplied diffs were reviewed; unchanged code and omitted context were not analyzed.</p>
          {review.coverage.partial && <p>Partial status can reflect incomplete input or unreliable finding locations. Check the warnings below.</p>}
          <details><summary>View analyzed files</summary><ul>{review.coverage.analyzed_files.map((file) => <li key={file}><code>{file}</code></li>)}</ul></details>
          {review.coverage.files_not_retrieved > 0 && <p>{review.coverage.files_not_retrieved} file(s) could not be retrieved from GitHub.</p>}
          {review.coverage.skipped_files.length > 0 && <><h5>Skipped files</h5><ul>{review.coverage.skipped_files.map((file) => <li key={file.file_path}><code>{file.file_path}</code>: {file.reason}</li>)}</ul></>}
          {review.coverage.warnings.length > 0 && <ul>{review.coverage.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        </details>
        <details className="disclosure"><summary>Review scope & limitations</summary><p>{review.disclaimer}</p></details>
        <h4>AI-generated findings ({review.findings.length})</h4>
        {review.findings.length === 0 && <p className="muted">No significant issues were identified in the analyzed diffs. This does not establish that the PR is defect-free.</p>}
        <ul className="analysis-findings">{sortBySeverity(review.findings).map((finding, index) => <FindingCard key={index} severity={finding.severity} title={finding.title} path={finding.file_path} category={finding.category} location={<FindingLocation line={finding.diff_line} kind="patch" />} explanation={finding.explanation} fix={finding.recommended_fix} />)}</ul>
        <p>{savedPath ? <Link className="button-secondary" to={savedPath}>Open saved review →</Link>
          : <span className="input-help">A saved-review link was not provided. Check <Link to="/reviews/history">Review History</Link> before considering another analysis.</span>}</p>
      </div>}
    </section>
  )
}
