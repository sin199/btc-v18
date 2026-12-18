// W14-F1. The private browser records real observations, never a historical signal stream.
import {F} from './v18/engine.mjs'
import {WINDOW,HORIZON,judgement,resolveBars,exchangeNow,candles,csv} from './journal.mjs'

export function evidence(rows,usable=true){
  const all=[...rows].sort((a,b)=>a.end-b.end)
  let n=0,right=0,next=0
  // Include only the settled prefix. A delayed lookup cannot silently drop a loss.
  for(const r of all){
    if(r.end<next)continue
    if(!r.result)break
    n++
    right+=Number(judgement(r).delayed)
    next=r.end+HORIZON
  }
  if(!usable||!n)return {n,right,range:null}
  // Normal mixture of bounded-difference test supermartingales. One interval per market.
  const rho=5,v=rho+n/4,alpha=.025
  const radius=Math.sqrt(v*Math.log(v/(rho*alpha*alpha)))/n
  return {n,right,range:[Math.max(0,right/n-radius),Math.min(1,right/n+radius)]}
}

export function tally(rows){
  const done=rows.filter(r=>r.result).map(judgement)
  const n=done.length
  return {n,right:done.filter(q=>q.delayed).length,wins:done.filter(q=>q.net>0).length,
    mean:n?done.reduce((total,q)=>total+q.net,0)/n:null,pending:rows.length-n}
}

const day=288*F
const venues=['okx','bn']
const validTime=t=>Number.isSafeInteger(t)&&t>0&&t%F===0
const keyFor=r=>r.venue+'.'+r.end

// All entries, including pending rows, stay within the model digest and this site's origin.
export function tracker({storage,hash,models,clock=exchangeNow,history=candles,
  visible=()=>true,lock=(_,fn)=>fn(),wall=Date.now}){
  const prefix='btc.simple.f1.'+hash+'.',items=new Map(),windows=new Map()
  const jobs=new Set(),lastTry=new Map(),due={bn:0,okx:0}
  let invalid=false,volatile=!storage,rev=0
  function fault(){invalid=true;rev++}
  function read(key){
    try{return storage?.getItem(prefix+key)??null}catch{volatile=true;rev++;return null}
  }
  function write(key,value){
    try{storage?.setItem(prefix+key,JSON.stringify(value))}catch{volatile=true}
    rev++
  }
  function accept(id,value){
    const r=JSON.parse(value)
    const m=models[r.venue]
    if(!m||!venues.includes(r.venue)||r.start!==m.start||r.kind!==m.kind||r.cut!==m.cut||
      !validTime(r.end)||r.end>m.expires||keyFor(r)!==id)throw Error('记录不属于本模型')
    csv([r]) // Original V19 validation covers both prices, side, threshold and observation clock.
    const prev=items.get(id)
    if(prev&&csv([{...prev,result:null}])!==csv([{...r,result:null}]))throw Error('初始记录被改动')
    if(prev?.result&&csv([prev])!==csv([r]))throw Error('已核对记录被改动')
    if(!prev||(!prev.result&&r.result)){items.set(id,r);rev++}
  }
  function load(id,value){
    if(value==null)return
    try{
      if(id.startsWith('seen.')){
        const [tag,k,d]=id.split('.'),ticks=JSON.parse(value)
        if(tag!=='seen'||!venues.includes(k)||!Array.isArray(ticks)||ticks.length>288||
           !ticks.every(t=>validTime(t)&&Math.floor(t/day)===Number(d)&&
             t>models[k].start&&t<=models[k].expires))throw Error('覆盖记录异常')
        const set=windows.get(id)||new Set()
        for(const t of ticks)set.add(t)
        windows.set(id,set)
        rev++
      }else accept(id,value)
    }catch{fault()}
  }
  try{
    for(let j=0;j<(storage?.length||0);j++){
      const key=storage.key(j)
      if(key?.startsWith(prefix))load(key.slice(prefix.length),storage.getItem(key))
    }
  }catch{volatile=true}
  function changed(event){
    if(event.key==null||event.key?.startsWith(prefix)&&event.newValue==null){fault();return}
    if(event.key.startsWith(prefix))load(event.key.slice(prefix.length),event.newValue)
  }
  function list(k){
    return [...items.values()].filter(r=>r.venue===k).sort((a,b)=>b.end-a.end)
  }
  function coverage(k){
    const times=[]
    for(const [id,set] of windows)if(id.startsWith('seen.'+k+'.'))times.push(...set)
    return {n:times.length,span:times.length?(Math.max(...times)-Math.min(...times))/F+1:0}
  }
  function capture(m,d,q,at,last){
    if(!visible())return
    const k=m.venue,t=d.end
    if(!validTime(t)||at<t||at>=t+WINDOW||q.end!==t||!Number.isFinite(at))return
    if(m.start!==models[k].start||m.kind!==models[k].kind||m.cut!==models[k].cut||
      t<=m.start||t>m.expires){fault();return}
    const stamp='seen.'+k+'.'+Math.floor(t/day)
    if(!windows.get(stamp)?.has(t)){
      load(stamp,read(stamp))
      const set=windows.get(stamp)||new Set()
      if(!set.has(t)){
        set.add(t)
        windows.set(stamp,set)
        write(stamp,[...set])
      }
    }
    if(!q.side||q.cooldown||last===t||q.cut!==m.cut)return
    const id=k+'.'+t
    load(id,read(id))
    if(items.has(id))return
    const row={venue:k,kind:m.kind,start:m.start,end:t,recorded:Math.floor(at),
      side:q.side,close:q.close,long:q.long,short:q.short,cut:q.cut}
    try{accept(id,JSON.stringify(row));write(id,row)}catch{fault()}
  }
  function settle(r,bars,at){
    const id=keyFor(r)
    load(id,read(id))
    const first=items.get(id)
    if(!first||first.result)return
    const result=resolveBars(first,bars,at)
    const row={...first,result}
    accept(id,JSON.stringify(row))
    write(id,row)
    lastTry.delete(id)
  }
  function inspect(m,d,q,at,last){
    if(!visible())return
    try{
      capture(m,d,q,at,last)
      if(!visible())return
      for(const r of list(m.venue)){
        if(r.result||r.end+HORIZON>d.end||r.end<d.bars[0][0])continue
        try{settle(r,d.bars,Math.floor(at))}catch{ /* retain pending until independent lookup */ }
      }
    }catch{fault()}
  }
  async function retry(k,force=false){
    const now=wall()
    if(!visible()||jobs.has(k)||(!force&&now<due[k]))return
    due[k]=now+30000
    const pending=list(k).filter(r=>!r.result&&r.end+HORIZON<=now+60000)
    if(!pending.length)return
    jobs.add(k);rev++
    try{
      const at=await clock(k)
      const ready=pending.filter(r=>r.end+HORIZON<=at).sort((a,b)=>
        (lastTry.get(keyFor(a))||0)-(lastTry.get(keyFor(b))||0)||a.end-b.end)
      for(const r of ready.slice(0,4)){
        if(!visible())break
        lastTry.set(keyFor(r),wall())
        try{
          const bars=await history(r,at)
          await lock(['simple',r.kind,k,r.start].join('.'),()=>{
            if(visible())settle(r,bars,at)
          })
        }catch{ /* no assumed fill for missing bars */ }
      }
    }catch{ /* clock unavailable, keep pending */ }
    finally{jobs.delete(k);rev++}
  }
  return {inspect,changed,list,coverage,retry,busy:k=>jobs.has(k),exportCSV:k=>csv(list(k)),
    get rev(){return rev},get usable(){return !invalid&&!volatile},
    get problem(){return invalid?'记录完整性异常，暂停估计。':volatile?'本机存储不可用或已满，请及时导出。':''}}
}

const percent=(a,b)=>b?(100*a/b).toFixed(1)+'%':'—'
const stamp=t=>new Date(t+28800000).toISOString().slice(5,16).replace('T',' ')
export function paintForward(doc,log,k){
  const el=id=>doc.getElementById(id)
  const rows=log.list(k),s=tally(rows),ev=evidence(rows,log.usable),c=log.coverage(k)
  const name=k==='okx'?'OKX':'币安'
  const status=!log.usable?'记录受限':!ev.n?'等待样本':ev.range[0]>.5?'已观察时段优于随机':
    ev.range[1]<.5?'已观察时段弱于随机':'方向优势未证实'
  el('verdict').textContent=status
  el('observed').textContent=name+' · 前台核验 '+c.n+' 次收盘 · '+s.n+' 条已核对 · '+s.pending+' 条待核对'
  el('range').textContent=log.problem||(ev.range?
    '去掉重叠时段，连续核完 '+ev.n+' 条，方向正确 '+ev.right+' 条。已观察时段的正确率区间约为 '+
      Math.floor(100*ev.range[0])+'% 至 '+Math.ceil(100*ev.range[1])+'%。':
    '暂时不能可靠估计下一次的胜率。新提醒满一小时后自动核对。')
  el('seen').textContent=c.span?'从首次到最近一次，按时检查了 '+c.n+' / '+c.span+' 个五分钟收盘。未检查的时段没有补录。':
    '保持前台，等待收盘后 90 秒内完成首次检查。'
  const detail=(a)=>a.n?a.right+'/'+a.n+' 正确，'+a.wins+'/'+a.n+' 扣费后盈利':'暂无已核对记录'
  for(const [id,side] of [['upTest',1],['downTest',-1]])
    el(id).textContent=detail(tally(rows.filter(r=>r.side===side)))
  el('overall').textContent=s.n?'方向正确 '+percent(s.right,s.n)+'，扣费后盈利 '+percent(s.wins,s.n)+
    '。每笔 1 万 USDT，平均 '+(s.mean>0?'+':'')+s.mean.toFixed(2)+' USDT。':'暂时没有已核对的盈亏。'
  el('recent').textContent=rows.slice(0,5).map(r=>{
    const v=judgement(r)
    return stamp(r.end)+(r.side>0?' 看多 ':' 看空 ')+(v?(v.delayed?'正确':'未猜对')+
      (v.net>0?' · 盈利':' · 未盈利'):'· 待核对')
  }).join('\n')
  el('checkLive').disabled=!s.pending||log.busy(k)
  el('exportLive').disabled=!rows.length
}
