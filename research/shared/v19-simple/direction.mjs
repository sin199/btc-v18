// D1 exposes the signed direction component already used inside V19's path weights.
import {F,check,classify,factors} from './v18/engine.mjs'
import {series} from './v18/market.mjs'
import {netBP} from './v18/review.mjs'
import {predictOnset} from './onset.mjs'

export const H=12*F
export function direction(bank,snap){
  const {bars,end,htf}=snap
  const {trend}=classify(bank,bank.venue,bars,end,htf)
  const {a}=factors(bars,trend)
  const {w,rms}=bank.price
  const value=a.reduce((s,x,i)=>s+w[i]*Math.max(-5,Math.min(5,x/rms[i])),0)
  check(Number.isFinite(value),'方向项无效')
  return {side:Math.sign(value),value,trend}
}

export function result(r){
  if(!r.finish||!r.side)return null
  const gross=r.side*(r.finish/r.entry-1)*10000
  return {correct:r.side*(r.finish-r.entry)>0,gross,net:netBP(r.entry,r.finish,r.side,5,2)}
}
export function summarize(rows){
  const settled=rows.filter(r=>r.finish&&r.side)
  const scores=settled.map(result)
  return {n:settled.length,correct:scores.filter(s=>s.correct).length,
    wins:scores.filter(s=>s.net>0).length,net:scores.length?scores.reduce((t,s)=>t+s.net,0)/scores.length:null,
    pending:rows.filter(r=>!r.finish&&r.side).length,ties:rows.filter(r=>!r.side).length}
}

export function callAt(bank,settings,bars,htf){
  const end=bars.at(-1)[0]+F
  check(bars.length===289&&end>settings.start&&end<=settings.expires&&bank.venue===settings.venue)
  for(const r of bars.slice(-13)){
    check(Math.abs(r[4]/r[7]-1)<.05&&Math.abs(r[4]/r[8]-1)<.05,'基差异常')
  }
  const closed=htf.map((group,i)=>group.filter(r=>r[0]+(i?4:1)*H<=end))
  const {side,trend,value}=direction(bank,{bars,htf:closed,end})
  const q=predictOnset(bank,bars,trend,settings.cut)
  return {end,side,value,close:bars.at(-1)[4],long:q.long,short:q.short,cut:settings.cut,
    rule:q.side?'cross':'below',alert:q.side}
}

export function playback(bank,settings,bars,htf){
  const complete=[]
  for(let i=288;i+12<bars.length;i++){
    const r=callAt(bank,settings,bars.slice(i-288,i+1),htf)
    check(bars[i+2][0]===r.end+F&&bars[i+12][0]+F===r.end+H)
    complete.push({...r,entry:bars[i+2][1],finish:bars[i+12][4]})
  }
  return complete
}

// end is exclusive. Always validate the contract, all timestamps and final-candle flags.
export async function page(k,type,end,count,archived=false){
  check(['okx','bn'].includes(k)&&['swap','idx','mark'].includes(type)&&count>0&&count<=300)
  const idx=type==='idx',mark=type==='mark'
  const bn=idx?'indexPriceKlines?pair=BTCUSDT':mark?'markPriceKlines?symbol=BTCUSDT':'klines?symbol=BTCUSDT'
  const ok=idx?'index-candles':mark?'mark-price-candles':archived?'history-candles':'candles'
  const path=k==='bn'?'https://fapi.binance.com/fapi/v1/'+bn+'&interval=5m&endTime='+(end-1):
    'https://www.okx.com/api/v5/market/'+ok+'?instId='+(idx?'BTC-USDT':'BTC-USDT-SWAP')+'&bar=5m&after='+end
  const res=await fetch(path+'&limit='+count,{credentials:'omit',redirect:'error',cache:'no-store',
    referrerPolicy:'no-referrer',signal:AbortSignal.timeout(11000)})
  check(res.ok,'历史行情 HTTP '+res.status)
  const raw=await res.json()
  check(k==='bn'?Array.isArray(raw):raw.code==='0'&&Array.isArray(raw.data),'历史行情返回异常')
  return series(k,k==='bn'?raw:raw.data,end,F,count,type==='swap')
}

export async function rolling(bank,settings,d,fetchPage=page){
  const k=bank.venue
  check(d.end-299*F>settings.start,'当前模型尚未满 24 个可核对小时')
  const [old,idx,mark]=await Promise.all([
    fetchPage(k,'swap',d.end-289*F,299),
    fetchPage(k,'idx',d.end-13*F,299),
    fetchPage(k,'mark',d.end-13*F,299)])
  const bars=old.concat(d.bars).map(r=>r.slice())
  check(bars.length===588&&bars.every((b,i)=>b[0]===d.end-(588-i)*F))
  for(let i=0;i<299;i++){
    const b=bars[i+276]
    check(idx[i][0]===b[0]&&mark[i][0]===b[0])
    b[7]=idx[i][4];b[8]=mark[i][4]
  }
  return playback(bank,settings,bars,d.htf)
}
