// Only observed signals enter this book. Results are derived from final exchange candles.
import {F,check} from './v18/engine.mjs'
import {request,series} from './v18/market.mjs'
import {netBP} from './v18/review.mjs'

export const HORIZON=12*F,WINDOW=90000
export const markets=['bn','okx']
export const prefix='btc.v19.live.1.'
const bar=t=>Number.isSafeInteger(t)&&t>0&&t%F===0
const positive=v=>Number.isFinite(v)&&v>0
const identity=r=>prefix+[r.kind,r.venue,r.start,r.end].join('.')
const stamp=t=>new Date(t).toISOString()
const validTime=(t,start)=>Number.isSafeInteger(t)&&t>=start

function checked(r){
 check(r.kind==='V19-W08'&&markets.includes(r.venue)&&bar(r.start)&&bar(r.end)&&
   r.end>r.start&&r.end<=r.start+30*288*F&&validTime(r.recorded,r.end)&&
   r.recorded<r.end+WINDOW&&positive(r.close)&&[1,-1].includes(r.side)&&
   [r.long,r.short,r.cut].every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&
   r.cut>0&&Math.max(r.long,r.short)>=r.cut&&Math.sign(r.long-r.short)===r.side,
   '信号字段异常')
 if(r.result){
  check(positive(r.result.entry)&&positive(r.result.finish)&&
    validTime(r.result.checked,r.end+HORIZON),'复盘字段异常')
 }
 return r
}

export function judgement(r){
 if(!r.result)return null
 const {entry,finish}=r.result
 return {right:r.side*(finish-r.close)>0,delayed:r.side*(finish-entry)>0,
  net:netBP(entry,finish,r.side,5,2)}
}

export function stats(rows){
 const done=rows.filter(r=>r.result)
 const scores=done.map(judgement)
 const right=scores.filter(x=>x.right).length,delayed=scores.filter(x=>x.delayed).length
 return {n:done.length,right,delayed,pending:rows.length-done.length,
  mean:done.length?scores.reduce((a,x)=>a+x.net,0)/done.length:null}
}

export function resolveBars(r,bars,exchangeTime){
 checked(r)
 const end=r.end+HORIZON
 check(!r.result&&validTime(exchangeTime,end),'尚未到期或已核对')
 const slice=bars.filter(b=>b[0]>=r.end&&b[0]<end)
 check(slice.length===12&&slice.every(([t,o,h,l,c])=>[o,h,l,c].every(positive)&&
  l<=Math.min(o,c)&&h>=Math.max(o,c))&&slice.every((b,j)=>b[0]===r.end+j*F),'到期行情不完整')
 // Row 0 opens at T. Row 1 opens at T+5 min and row 11 closes at T+60 min.
 return {entry:slice[1][1],finish:slice[11][4],checked:exchangeTime}
}

export class Journal{
 constructor(storage){
  this.storage=storage
  this.volatile=!storage
  this.invalid=false
  this.items=new Map()
  try{
   for(let j=0;j<storage?.length;j++){
    const key=storage.key(j)
    if(key?.startsWith(prefix))this.read(key)
   }
  }catch{this.volatile=true}
 }
 read(key){
  let raw
  try{raw=this.storage?.getItem(key)}catch{this.volatile=true}
  if(raw!=null)try{
   const row=checked(JSON.parse(raw))
   check(identity(row)===key)
   if(!this.items.get(key)?.result)this.items.set(key,row)
  }catch{this.invalid=true}
  return this.items.get(key)
 }
 write(r){
  const key=identity(checked(r))
  this.items.set(key,r)
  try{this.storage?.setItem(key,JSON.stringify(r))}catch{this.volatile=true}
  return r
 }
 list(venue){
  return [...this.items.values()].filter(r=>!venue||r.venue===venue).sort((a,b)=>b.end-a.end)
 }
 last(settings){
  const {kind,venue,start}=settings
  return this.list(venue).find(r=>r.kind===kind&&r.start===start)?.end||0
 }
 observe(settings,q,recorded){
  if(!q.side||q.cooldown||recorded<q.end||recorded>=q.end+WINDOW)return null
  const {kind,venue,start,expires,cut}=settings
  check(q.cut===cut&&q.end<=expires,'参数已失效')
  const {end,side,close,long,short}=q
  const r=checked({kind,venue,start,end,recorded,side,close,long,short,cut})
  const existing=this.read(identity(r))
  if(existing)return existing
  const last=this.last(settings)
  if(last&&end-last<=6*F)return null
  return this.write(r)
 }
 settle(row,bars,exchangeTime){
  const r=this.read(identity(row))
  if(!r||r.result)return false
  const result=resolveBars(r,bars,exchangeTime)
  this.write({...r,result})
  return true
 }
}

export async function exchangeNow(k){
 const before=Date.now()
 const raw=await request(k,'time')
 const after=Date.now(),now=Number(k==='bn'?raw.serverTime:raw[0].ts)
 check(Number.isSafeInteger(now)&&after-before<6000&&Math.abs(now-after)<60000,'结算时钟未核验')
 return now
}

export async function candles(r,now){
 checked(r)
 const end=r.end+HORIZON
 check(validTime(now,end),'尚未到期')
 const bn=r.venue==='bn'
 const url=bn?
  'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m&startTime='+r.end+'&endTime='+(end-1)+'&limit=12':
  'https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=5m&after='+end+'&limit=12'
 const res=await fetch(url,{signal:AbortSignal.timeout(9500),credentials:'omit',cache:'no-store',
  referrerPolicy:'no-referrer',redirect:'error'})
 check(res.ok,'历史行情不可用')
 const raw=await res.json()
 const rows=bn?raw:raw.data
 check((bn||raw.code==='0')&&Array.isArray(rows)&&rows.length===12,'缺少到期数据')
 return series(r.venue,rows,end,F,12,true)
}

export function csv(rows){
 const head='version,venue,model_start_utc,signal_utc,observed_utc,side,signal_close,long_score,short_score,threshold,expires_utc,status,checked_utc,entry_5m,close_60m,right_from_signal,right_after_5m,net_bp_5m_fee5_slip2'
 const lines=rows.map(row=>{
  const r=checked(row),j=judgement(r)
  return [r.kind,r.venue,stamp(r.start),stamp(r.end),stamp(r.recorded),r.side,r.close,r.long,r.short,
   r.cut,stamp(r.end+HORIZON),j?'settled':'pending',j?stamp(r.result.checked):'',
   r.result?.entry,r.result?.finish,j?.right,j?.delayed,j?.net].join(',')
 })
 return [head,...lines].join('\r\n')+'\r\n'
}
