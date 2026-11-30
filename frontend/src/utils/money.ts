/** Display only. Backend decimal strings remain authoritative for accounting. */
export function formatUSD(value:string,estimate=false):string {
  if(!/^\d+(?:\.\d{1,8})?$/.test(value)||!Number.isFinite(Number(value)))return 'Unavailable'
  const amount=Number(value)
  if(!estimate&&amount>0&&amount<0.01)return '<$0.01'
  return new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',minimumFractionDigits:2,maximumFractionDigits:estimate?8:2}).format(amount)
}
export function editableUSD(value:string):string {
  if(!/^\d+(?:\.\d{1,8})?$/.test(value))return value
  const [whole,decimals='']=value.split('.')
  return `${whole}.${decimals.replace(/0+$/,'').padEnd(2,'0')}`
}
