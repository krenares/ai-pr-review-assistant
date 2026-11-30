import { apiFetch } from './http'
import { apiBaseUrl } from './config'
export interface Policy { fetch_enabled:boolean; static_enabled:boolean; ai_enabled:boolean; providers:string[]; monthly_reviews:number; monthly_usd:string; input_tokens:number; output_tokens:number }
export interface Allowance { policy:Policy; month:string; consumed_reviews:number; reserved_usd:string; remaining_reviews:number; remaining_usd:string }
export async function allowance(userId?:string,policy?:Policy,signal?:AbortSignal):Promise<Allowance> {
  const path=userId ? `/api/admin/allowances/${encodeURIComponent(userId)}` : '/api/account/allowance'
  const response=await apiFetch(apiBaseUrl+path,{method:policy?'POST':'GET',signal,headers:policy?{'Content-Type':'application/json'}:undefined,...(policy?{body:JSON.stringify(policy)}:{})})
  if(!response.ok) throw new Error(response.status===503?'Permissions are unavailable; the quota migration may be pending.':'Unable to read or update permissions.')
  const data=await response.json()
  if(!data || !data.policy || !['fetch_enabled','static_enabled','ai_enabled'].every(k=>typeof data.policy[k]==='boolean') || !Array.isArray(data.policy.providers) || !data.policy.providers.every((p:unknown)=>['openai','claude','gemini'].includes(p as string)) || !Number.isSafeInteger(data.remaining_reviews) || data.remaining_reviews<0 || typeof data.remaining_usd!=='string')throw new Error('Invalid allowance response.')
  return data
}
