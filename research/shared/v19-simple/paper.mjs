// An isolated ledger. Simulated directional calls are never passed to the V19 signal book.
import {F,check} from './v18/engine.mjs'
import {H,direction,result,rolling,page} from './direction.mjs'
import {exchangeNow} from './journal.mjs'

const flags=['below','cross','expired','cooldown']
const positive=n=>Number.isFinite(n)&&n>0
const valid=(r,m)=>Number.isSafeInteger(r.end)&&r.end%F===0&&r.end>m.start&&r.end<=m.expires&&
  Number.isSafeInteger(r.seen)&&r.seen>=r.end&&r.seen<r.end+F&&[-1,0,1].includes(r.side)&&
  positive(r.close)&&flags.includes(r.rule)&&[-1,0,1].includes(r.alert)&&
  Number.isFinite(r.ratio)&&r.ratio>=0&&r.ratio<=1/m.cut&&
  (r.entry===null&&r.finish===null&&r.checked===null||
    positive(r.entry)&&positive(r.finish)&&Number.isSafeInteger(r.checked)&&r.checked>=r.end+H)
const pack=r=>[r.end,r.seen,r.side,r.close,r.ratio,r.rule,r.alert,r.entry,r.finish,r.checked]
function unpack([end,seen,side,close,ratio,rule,alert,entry,finish,checked]){
  return {end,seen,side,close,ratio,rule,alert,entry,finish,checked}
}
const utc=t=>t?new Date(t).toISOString():''
export function sheet(k,rows,kind){
  const lines=['source,venue,decision_utc,observed_utc,direction,close,alert_state,raw_alert,entry_5m,finish_60m,correct,net_bp,checked_utc']
  for(const r of rows){
    const a=result(r)
    lines.push([kind,k,utc(r.end),utc(r.seen),r.side,r.close,r.rule,r.alert,r.entry,r.finish,
      a?.correct,a?.net,utc(r.checked)].join(','))
  }
  return lines.join('\r\n')+'\r\n'
}

export function notebook({hash,models,storage,visible,lock,readPage=page,replay=rolling,
                           clock=exchangeNow,now=Date.now,tilt=direction}){
  const prefix='v19.d1.'+hash+'.'
  const books={},sources={},cache={},attempts=new Map()
  let rev=0
  for(const k of ['bn','okx']){
    books[k]={rows:new Map(),problem:!storage,changed:false,next:0,busy:false}
    cache[k]={rows:[],end:0,loading:false,error:false,due:0}
    merge(k)
  }
  function merge(k){
    const b=books[k]
    try{
      const raw=storage?.getItem(prefix+k)
      if(!raw)return
      const list=JSON.parse(raw)
      check(Array.isArray(list)&&list.length<=8640)
      for(const values of list){
        const r=unpack(values)
        check(valid(r,models[k]))
        const prior=b.rows.get(r.end)
        if(prior){
          check(pack(prior).slice(0,7).every((v,i)=>v===values[i]))
          if(prior.finish){if(r.finish)check(r.finish===prior.finish&&r.entry===prior.entry);continue}
          if(!r.finish)continue
        }
        b.rows.set(r.end,r)
        rev++
      }
    }catch{b.problem=true;rev++}
  }
  function persist(k){
    const b=books[k]
    if(!b.changed)return
    rev++;b.changed=false
    try{
      if(!b.problem)storage.setItem(prefix+k,JSON.stringify([...b.rows.values()].map(pack)))
    }catch{b.problem=true}
  }
  function settle(k,t,bars,at){
    const b=books[k],r=b.rows.get(t)
    if(!r||r.finish||r.end+H>at)return false
    const subset=bars.filter(x=>x[0]>=t&&x[0]<t+H)
    if(subset.length!==12||!subset.every(([time,o,h,l,c],i)=>time===t+i*F&&
      [o,h,l,c].every(positive)&&l<=Math.min(o,c)&&h>=Math.max(o,c)))return false
    const next={...r,entry:subset[1][1],finish:subset[11][4],checked:Math.floor(at)}
    check(valid(next,models[k]))
    b.rows.set(t,next)
    b.changed=true
    return true
  }
  // Called only under the existing per-venue lock, after all live checks.
  function observe(m,d,q,at,bank){
    if(!visible()||at<d.end||at>=d.end+F||q.end!==d.end||at-d.trade.t>=12000||d.trade.t>at+1600)return
    const k=m.venue,b=books[k]
    try{
      check(m.start===models[k].start&&q.cut===models[k].cut&&bank.venue===k)
      merge(k)
      const t=d.end
      if(!b.rows.has(t)){
        const score=Math.max(q.long,q.short)
        const alert=score>=m.cut?Math.sign(q.long-q.short):0
        const r={end:t,seen:Math.floor(at),side:tilt(bank,d).side,close:q.close,ratio:score/m.cut,
          rule:!alert?'below':q.cooldown?'cooldown':at>=t+90000?'expired':'cross',
          alert,entry:null,finish:null,checked:null}
        check(valid(r,m))
        b.rows.set(t,r)
        b.changed=true
      }
      for(const r of b.rows.values()){
        if(!r.finish&&r.end+H<=d.end&&d.bars.length>=12&&r.end>=d.bars[0][0])settle(k,r.end,d.bars,at)
      }
      persist(k)
      sources[k]={m,bank,d}
      rev++
    }catch{b.problem=true;rev++}
  }
  async function retry(k,force=false){
    const b=books[k],time=now()
    if(!visible()||b.busy||!force&&time<b.next)return
    b.next=time+30000
    const wait=[...b.rows.values()].filter(r=>!r.finish&&r.end+H<=time+60000)
    if(!wait.length)return
    b.busy=true;rev++
    try{
      const at=await clock(k)
      const due=wait.filter(r=>r.end+H<=at).sort((a,c)=>
        (attempts.get(k+a.end)||0)-(attempts.get(k+c.end)||0)||a.end-c.end)
      for(const r of due.slice(0,4)){
        if(!visible())break
        attempts.set(k+r.end,time)
        try{
          const rows=await readPage(k,'swap',r.end+H,12,true)
          const m=models[k]
          await lock(['simple',m.kind,k,m.start].join('.'),()=>{
            if(!visible())return
            merge(k)
            if(settle(k,r.end,rows,at))persist(k)
          })
        }catch{/* A missing candle leaves an explicit pending call. */}
      }
    }catch{/* No trusted clock, no outcome. */}
    finally{b.busy=false;rev++}
  }
  async function history(k,force=false){
    const source=sources[k],slot=cache[k]
    if(!source||!visible()||slot.loading||slot.end===source.d.end||!force&&now()<slot.due)return
    slot.loading=true;slot.error=false;rev++
    try{
      const rows=await replay(source.bank,source.m,source.d,readPage)
      check(rows.length===288&&rows.at(-1).end+H===source.d.end)
      slot.rows=rows.reverse()
      slot.end=source.d.end
    }catch{slot.error=true;slot.due=now()+60000}
    finally{slot.loading=false;rev++}
  }
  function changed(event){
    for(const k of ['bn','okx']){
      if(event.key===prefix+k&&event.newValue)merge(k)
      else if(event.key===null||event.key===prefix+k){books[k].problem=true;rev++}
    }
  }
  return {observe,retry,history,changed,get rev(){return rev},
    list:k=>[...books[k].rows.values()].sort((a,b)=>b.end-a.end),
    get:(k,t)=>books[k].rows.get(t),past:k=>cache[k],problem:k=>books[k].problem,
    busy:k=>books[k].busy}
}
