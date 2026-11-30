import type { ReviewEstimate } from '../api/reviewEstimate'
import { formatUSD } from '../utils/money'
export default function ReservationPreview({data,expired}:{data:ReviewEstimate;expired:boolean}) {
  const messages:Record<string,string>={
    provider_disabled:'This provider is disabled by the server. Your allowance cannot enable it.',
    credential_missing:'Provider credentials are unavailable on the server. Contact your administrator.',
    permission_denied:'Your account is not permitted to request this review.',
    input_limit:`The required input bound (${data.input_token_bound.toLocaleString()}) exceeds your ${data.input_allowance?.toLocaleString()}-token cap. Ask an administrator to review the cap; it has not been changed.`,
    output_limit:'Your output-token cap is too small to request a structured review.',
    review_limit:'Your monthly review count is exhausted.',spend_limit:'Your remaining budget cannot cover this reservation.',
    model_input_limit:'This input exceeds the model’s verified pricing scope. No reservation is available.',
  }
  return <div className="reservation-preview" aria-label="Reservation estimate">
    <div className="section-heading"><h5>Estimated maximum reservation</h5><strong className="reservation-price">{data.max_reservation_usd===null?'Unavailable':formatUSD(data.max_reservation_usd,true)}</strong></div>
    <p className="input-help">{data.input_token_bound.toLocaleString()} input-bound tokens · up to {data.output_token_cap.toLocaleString()} output tokens · {data.planned_files} file(s){data.partial?' · Partial PR scope':''}</p>
    <p className="input-help">A conservative allowance hold, not a guaranteed final charge. Preview creates no reservation. Limits and PR content are checked again when you analyze.</p>
    {expired&&<p className="pr-warning" role="status">Preview expired. Refresh it before analyzing.</p>}
    {data.blocking_reasons.length>0&&<ul className="reservation-blockers">{data.blocking_reasons.map(r=><li key={r}>{messages[r]}</li>)}</ul>}
    <details className="disclosure"><summary>Pricing & scope details</summary><p className="input-help">{data.repository} #{data.number} · {data.model}. Pricing checked {new Date(data.pricing_checked_at).toLocaleString()}; expires {new Date(data.pricing_expires_at).toLocaleString()}. This preview expires {new Date(data.valid_until).toLocaleTimeString()}.</p></details>
  </div>
}
