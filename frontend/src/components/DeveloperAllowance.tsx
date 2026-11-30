import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useAuth } from '../auth/AuthContext'
import { allowance } from '../api/allowances'
import type { Allowance, Policy } from '../api/allowances'
export function DeveloperWorkspace({action,children}:{action?:'fetch'|'static';children?:ReactNode}) {
  const {isAdmin}=useAuth()
  const [version,setVersion]=useState(0)
  const [data,setData]=useState<Allowance|null>(null),[error,setError]=useState('')
  useEffect(()=>{if(isAdmin)return;const c=new AbortController();allowance(undefined,undefined,c.signal).then(setData).catch(()=>{if(!c.signal.aborted)setError('Permissions are unavailable. Contact your administrator.')});return()=>c.abort()},[isAdmin,version])
  if(isAdmin)return <>{children}</>
  const permitted=data && (!action || (action==='fetch'?data.policy.fetch_enabled:data.policy.static_enabled))
  return <><section className="panel" aria-label="Your monthly allowance"><h3>Monthly allowance</h3><button type="button" className="button-secondary" onClick={()=>setVersion(v=>v+1)}>Refresh allowance</button>{error?<p role="alert">{error}</p>:data?<><p>{data.remaining_reviews} AI reviews remaining · ${data.remaining_usd} estimated allowance remaining ({data.month}, UTC)</p><p className="input-help">AI {data.policy.ai_enabled?'permitted':'disabled'} · Providers: {data.policy.providers.join(', ')||'None'}. Holds include failed and uncertain requests; these are estimates, not invoice limits.</p></>:<p role="status">Loading permissions…</p>}</section>{permitted?children:action&&<p className="notice">This action is not currently permitted. Ask your administrator to update your permissions.</p>}</>
}
export function PolicyEditor({userId}:{userId:string}) {
  const [data,setData]=useState<Allowance|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  async function load(){setBusy(true);try{setData(await allowance(userId));setError('')}catch{setError('Permissions could not be loaded. Migration 0007 may be pending.')}finally{setBusy(false)}}
  async function save(){if(!data)return;setBusy(true);try{setData(await allowance(userId,data.policy));setError('Permissions saved.')}catch{setError('Permissions could not be saved.')}finally{setBusy(false)}}
  const change=(update:Partial<Policy>)=>setData(d=>d?{...d,policy:{...d.policy,...update}}:d)
  return <details className="analysis-coverage"><summary>Developer permissions & quota</summary><button className="button-secondary" disabled={busy} onClick={()=>void load()}>Load permissions</button>{error&&<p role="status">{error}</p>}{data&&<div className="quota-editor"><p>{data.consumed_reviews} consumed this month · ${data.reserved_usd} permanently reserved</p>{(['fetch_enabled','static_enabled','ai_enabled'] as const).map(k=><label key={k}><input type="checkbox" disabled={busy} checked={data.policy[k]} onChange={e=>change({[k]:e.target.checked})}/>{k==='fetch_enabled'?'Fetch pull requests':k==='static_enabled'?'Run static scans':'Run AI reviews'}</label>)}{['openai','claude','gemini'].map(p=><label key={p}><input type="checkbox" disabled={busy} checked={data.policy.providers.includes(p)} onChange={e=>change({providers:e.target.checked?[...data.policy.providers,p]:data.policy.providers.filter(x=>x!==p)})}/>{p}</label>)}{(['monthly_reviews','monthly_usd','input_tokens','output_tokens'] as const).map(k=><label key={k}>{({monthly_reviews:'Monthly AI review count',monthly_usd:'Monthly estimated USD limit',input_tokens:'Maximum input token bound',output_tokens:'Maximum output tokens'})[k]}<input disabled={busy} type="number" min="0" step={k==='monthly_usd'?'0.00000001':'1'} value={data.policy[k]} onChange={e=>change({[k]:k==='monthly_usd'?e.target.value:Number(e.target.value)})}/></label>)}<p className="input-help">Global provider switches, approved pricing and server limits still apply. Reducing allowances never refunds consumed holds. Administrators retain their separate global execution controls.</p><button className="button-primary" disabled={busy} onClick={()=>void save()}>Save permissions</button></div>}</details>
}
