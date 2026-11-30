import { apiFetch } from './http'
import { apiBaseUrl } from './config'
import type { ReviewProvider } from './reviews'
export interface ReviewEstimate {
  repository:string; number:number; provider:ReviewProvider; model:string
  estimate_kind:'conservative_reservation_not_final_charge'; max_reservation_usd:string|null
  input_token_bound:number; input_allowance:number|null; output_token_cap:number
  quota_sufficient:boolean; blocking_reasons:string[]; provider_enabled:boolean
  planned_files:number; partial:boolean; pricing_checked_at:string; pricing_expires_at:string
  pricing_hash:string; valid_until:string
}
const reasons=['provider_disabled','credential_missing','permission_denied','input_limit','output_limit','review_limit','spend_limit','model_input_limit']
const usd=(v:unknown)=>typeof v==='string'&&/^\d+(?:\.\d{1,8})?$/.test(v)
export async function previewReview(url:string,provider:ReviewProvider,model:string,signal:AbortSignal):Promise<ReviewEstimate> {
  try {
    const response=await apiFetch(`${apiBaseUrl}/api/reviews/estimate`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,provider,model}),signal:AbortSignal.any([signal,AbortSignal.timeout(30_000)])})
    if(!response.ok)throw new Error()
    const d=await response.json()
    if(!d||d.provider!==provider||d.model!==model||d.estimate_kind!=='conservative_reservation_not_final_charge'
      ||typeof d.repository!=='string'||!Number.isSafeInteger(d.number)||d.number<1
      ||![d.input_token_bound,d.output_token_cap,d.planned_files].every(n=>Number.isSafeInteger(n)&&n>=0)
      ||!(d.input_allowance===null||Number.isSafeInteger(d.input_allowance)&&d.input_allowance>=0)
      ||!(d.max_reservation_usd===null||usd(d.max_reservation_usd))
      ||typeof d.quota_sufficient!=='boolean'||typeof d.provider_enabled!=='boolean'||typeof d.partial!=='boolean'
      ||!Array.isArray(d.blocking_reasons)||d.blocking_reasons.some((r:unknown)=>typeof r!=='string'||!reasons.includes(r))
      ||!/^[0-9a-f]{64}$/.test(d.pricing_hash)||!['pricing_checked_at','pricing_expires_at','valid_until'].every(k=>typeof d[k]==='string'&&Number.isFinite(Date.parse(d[k])))
      ||Date.parse(d.valid_until)>Date.parse(d.pricing_expires_at)||Date.parse(d.pricing_checked_at)>=Date.parse(d.pricing_expires_at)
      ||(!d.provider_enabled&&!d.blocking_reasons.includes('provider_disabled'))
      ||(d.quota_sufficient&&d.blocking_reasons.some((r:string)=>!['provider_disabled','credential_missing'].includes(r)))
      ||(d.max_reservation_usd===null&&!d.blocking_reasons.includes('model_input_limit')))throw new Error()
    return d
  } catch {throw new Error('Reservation preview unavailable. Check your permissions and verified pricing, then refresh the preview. No AI review was requested.')}
}
