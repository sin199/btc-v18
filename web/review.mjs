// Offline only. No imports from the live market, model or browser state.
const minute=60000
function requireData(value){
 if(!value)throw Error('归档与复盘数据不一致')
}

export const reasonText={
 absent:'提前窗口内无提醒',late:'已错过启动阶段',wrong:'方向相反',delay:'等待后余幅不足',
 space:'余幅不足',used:'提醒已匹配其他事件',hit:'提前命中',noEvent:'窗口内无异动',
 duplicate:'已有更早提醒命中',no_price_window:'没有合格价格窗口',below_cut:'分数未达门槛',
 wrong_or_tied:'过线时反向或同分',cooldown:'被冷却拦截',missing_inputs:'缺少完整输入',
 end_censored:'超出评估边界'
}
export function netBP(entry,finish,s,fee,slip){
 const a=entry*(1+s*slip/1e4),b=finish*(1-s*slip/1e4)
 return (s*1e4*(b-a)-fee*(a+b))/entry
}
function alertReason(r,events){
 const windows=events.filter(e=>e.t-r.t>=10*minute&&e.t-r.t<=60*minute)
 if(!windows.length)return 'noEvent'
 const same=windows.filter(e=>e.s===r.s)
 if(!same.length)return 'wrong'
 const early=same.filter(e=>r.t<e.first)
 if(!early.length)return 'late'
 const room=early.filter(e=>r.s*(e.finish/r.close-1)>=.0075-1e-12)
 if(!room.length)return 'space'
 return room.some(e=>r.s*(e.finish/r.entries[1]-1)>=.005-1e-12)?'duplicate':'delay'
}

export function prepare(archive,supplement){
 const book={}
 for(const k of ['bn','okx']){
  const {paths,events,comparisons}=supplement[k]
  book[k]={comparisons}
  for(const model of ['R15','Price']){
   const moves=events[model].map(([t,s,start,finish,window,hit,reason,detail])=>{
    requireData(reasonText[reason]&&(!detail||reasonText[detail])&&[1,-1].includes(s))
    return {t,s,start,finish,first:t-(60-window)*minute,hit,reason,detail}
   }).sort((a,b)=>b.t-a.t)
   const paired=new Map(moves.filter(e=>e.hit).map(e=>[e.hit,e]))
   const rows=archive.filter(x=>x[0]===k&&x[1]===model).map(([, ,t,s,close,finish,right,hit,net])=>{
    const [entries,path]=paths[t]
    const event=paired.get(t)
    requireData(hit===!!event&&(!event||event.s===s)&&right===(s*(finish-close)>0))
    requireData(path.length===13&&path[0]===close&&path[12]===finish&&entries.length===3&&
     [...entries,...path].every(v=>Number.isFinite(v)&&v>0))
    requireData(Math.abs(netBP(entries[1],finish,s,10,0)-net)<.000501)
    const r={t,s,close,finish,right,hit,entries,path,event}
    r.reason=hit?'hit':alertReason(r,moves)
    return r
   }).sort((a,b)=>b.t-a.t)
   requireData(rows.length&&moves.length&&new Set(rows.map(r=>r.t)).size===rows.length)
   requireData(rows.filter(r=>r.hit).length===moves.filter(e=>e.hit).length)
   if(model==='R15'){
    const ref=comparisons.all.find(r=>r.method==='V18')
    requireData(ref.n===rows.length&&ref.events===moves.length&&ref.hits===paired.size)
   }
   book[k][model]={rows,moves}
  }
 }
 return book
}

export function evaluate(data,side,delay,fee,slip){
 const selected=x=>!side||x.s===side
 const rows=data.rows.filter(selected).map(r=>{
  const entry=r.entries[delay/5]
  return {...r,entry,net:netBP(entry,r.finish,r.s,fee,slip)}
 })
 const moves=data.moves.filter(selected),missed=moves.filter(e=>!e.hit)
 const hits=moves.length-missed.length,correct=rows.filter(r=>r.right).length
 const wrong=rows.filter(r=>!r.right),falseAlerts=rows.filter(r=>!r.hit)
 requireData(rows.length>0&&moves.length>0&&rows.length-falseAlerts.length===hits)
 return {rows,missed,hits,correct,wrong,falseAlerts,events:moves.length,
  net:rows.reduce((total,r)=>total+r.net,0)/rows.length,
  positive:rows.filter(r=>r.net>0).length}
}
