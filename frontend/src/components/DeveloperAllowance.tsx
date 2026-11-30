import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useAuth } from '../auth/AuthContext'
import { allowance } from '../api/allowances'
import type { Allowance, Policy } from '../api/allowances'
import { formatUSD, editableUSD } from '../utils/money'

const names: Record<string,string> = { openai:'OpenAI',claude:'Claude',gemini:'Gemini' }
type WorkspaceChildren = ReactNode | ((data:Allowance|null,refresh:()=>void)=>ReactNode)
export function DeveloperWorkspace({action,children}:{action?:'fetch'|'static';children?:WorkspaceChildren}) {
  const {isAdmin}=useAuth()
  const [version,setVersion]=useState(0)
  const [data,setData]=useState<Allowance|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(true)
  const refresh=()=>setVersion(v=>v+1)
  useEffect(()=>{
    if(isAdmin)return
    const c=new AbortController();setBusy(true);setError('')
    allowance(undefined,undefined,c.signal).then(setData).catch(()=>{
      if(!c.signal.aborted)setError('Permissions are unavailable. Refresh or contact your administrator.')
    }).finally(()=>{if(!c.signal.aborted)setBusy(false)})
    return()=>c.abort()
  },[isAdmin,version])
  const content=typeof children==='function'?children(data,refresh):children
  if(isAdmin)return <>{content}</>
  const permitted=data && !error && (!action || (action==='fetch'?data.policy.fetch_enabled:data.policy.static_enabled))
  const available=data?.policy.ai_enabled && data.remaining_reviews>0 && Number(data.remaining_usd)>0 && data.policy.providers.length>0
  return <><section className="panel allowance-panel" aria-label="Your monthly allowance" aria-busy={busy}>
    <div className="section-heading"><h3>Monthly allowance</h3><div className="action-row">
      <span className={`status-tag status-tag--${error?'warning':!data?'neutral':available?'success':'neutral'}`}>{error?'Status unknown':!data?'Checking allowance':available?'AI allowance available':'AI access restricted'}</span>
      <button type="button" className="button-secondary" disabled={busy} onClick={refresh}>{busy?'Refreshing…':'Refresh allowance'}</button></div></div>
    {error?<p role="alert" className="pr-error">{error}</p>:data?<>
      <dl className="allowance-grid"><div><dt>Reviews remaining</dt><dd>{data.remaining_reviews}<small> / {data.policy.monthly_reviews} this month</small></dd></div>
        <div><dt>Budget remaining</dt><dd>{formatUSD(data.remaining_usd)}<small> / {formatUSD(data.policy.monthly_usd)}</small></dd></div>
        <div><dt>Enabled providers</dt><dd className="allowance-providers">{data.policy.providers.map(p=><span key={p} className="status-tag">{names[p]}</span>)}{!data.policy.providers.length&&'None'}</dd></div></dl>
      <p className="input-help">{data.remaining_reviews} AI reviews remaining · {data.month} (UTC). {data.policy.ai_enabled?'Account permission granted; server provider availability still applies.':'AI reviews are disabled for your account.'}</p>
      <details className="disclosure"><summary>Allowance details</summary><p className="input-help">{data.consumed_reviews} consumed · {formatUSD(data.reserved_usd)} held. Failed and uncertain attempts retain their holds. Estimates are not provider invoice limits.</p>
        <p className="input-help">Input bound: {data.policy.input_tokens.toLocaleString()} tokens · Output cap: {data.policy.output_tokens.toLocaleString()} tokens.</p></details>
    </>:<p role="status">Loading permissions…</p>}</section>
    {permitted?content:action&&<p className="notice">This action is not currently permitted. Ask your administrator to update your permissions.</p>}</>
}
export function PolicyEditor({userId}:{userId:string}) {
  const [data,setData]=useState<Allowance|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false)
  const normalize=(d:Allowance)=>({...d,policy:{...d.policy,monthly_usd:editableUSD(d.policy.monthly_usd)}})
  async function load(){setBusy(true);setError('');setNotice('');try{setData(normalize(await allowance(userId)))}catch{setError('Permissions could not be loaded. Try again or check server availability.')}finally{setBusy(false)}}
  const valid=data && [data.policy.monthly_reviews,data.policy.input_tokens,data.policy.output_tokens].every(n=>Number.isSafeInteger(n)&&n>=0)
    && data.policy.monthly_reviews<=10000 && data.policy.input_tokens<=250000 && data.policy.output_tokens<=4000 && /^\d{1,5}(?:\.\d{1,8})?$/.test(data.policy.monthly_usd)
  async function save(){if(!data||!valid)return;setBusy(true);setError('');setNotice('');try{setData(normalize(await allowance(userId,data.policy)));setNotice('Permissions saved.')}catch{setError('Permissions could not be saved. Review the limits and try again.')}finally{setBusy(false)}}
  const change=(update:Partial<Policy>)=>{setData(d=>d?{...d,policy:{...d.policy,...update}}:d);setNotice('')}
  return <details className="analysis-coverage quota-settings"><summary>Developer permissions & quota</summary>
    <div className="action-row"><button type="button" className="button-secondary" disabled={busy} onClick={()=>void load()}>{busy?'Working…':data?'Reload permissions':'Load permissions'}</button></div>
    {error&&<p role="alert" className="pr-error">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {data&&<div className="quota-editor" aria-busy={busy}>
      <p className="input-help">{data.consumed_reviews} reviews consumed · {formatUSD(data.reserved_usd)} held · {formatUSD(data.remaining_usd)} remaining</p>
      <fieldset disabled={busy}><legend>Developer access</legend><div className="quota-checks">{(['fetch_enabled','static_enabled','ai_enabled'] as const).map(k=><label key={k}><input type="checkbox" checked={data.policy[k]} onChange={e=>change({[k]:e.target.checked})}/>{k==='fetch_enabled'?'Fetch pull requests':k==='static_enabled'?'Run static scans':'Run AI reviews'}</label>)}</div></fieldset>
      <fieldset disabled={busy}><legend>Allowed AI providers</legend><div className="quota-checks">{['openai','claude','gemini'].map(p=><label key={p}><input type="checkbox" checked={data.policy.providers.includes(p)} onChange={e=>change({providers:e.target.checked?[...data.policy.providers,p]:data.policy.providers.filter(x=>x!==p)})}/>{names[p]}</label>)}</div></fieldset>
      <div className="quota-limits">{(['monthly_reviews','monthly_usd','input_tokens','output_tokens'] as const).map(k=><label key={k}>{({monthly_reviews:'Monthly AI reviews',monthly_usd:'Monthly budget (USD)',input_tokens:'Input token bound',output_tokens:'Output token cap'})[k]}
        <input disabled={busy} type="number" min="0" max={k==='monthly_reviews'?10000:k==='input_tokens'?250000:k==='output_tokens'?4000:99999.99999999} step={k==='monthly_usd'?'0.00000001':'1'} value={k==='monthly_usd'?data.policy[k]:Number.isFinite(data.policy[k])?data.policy[k]:''}
          onChange={e=>change({[k]:k==='monthly_usd'?e.target.value:e.target.value===''?NaN:Number(e.target.value)})}/></label>)}</div>
      {!valid&&<p role="alert">Enter nonnegative whole-number limits and a USD amount with up to eight decimal places.</p>}
      <p className="input-help">These permissions never enable globally disabled providers. Reducing limits does not refund consumed holds.</p>
      <button type="button" className="button-primary" disabled={busy||!valid} onClick={()=>void save()}>Save permissions</button>
    </div>}</details>
}
