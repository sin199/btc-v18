const Compare=(()=>{
  const F=300000
  const stamp=t=>new Date(t+28800000).toISOString().slice(5,16).replace('T',' ')
  const bySide=s=>s===1?'多':s===-1?'空':'观望'
  function outcome(prices,asof,t,mins,s) {
    const start=t+F,end=start+mins*60000
    if(!s)return {status:'观望'}
    if(end>asof)return {status:'待到期',end}
    const x=prices.get(start),y=prices.get(end)
    if(!(x>0&&y>0))return {status:'缺价',end}
    const win=(y-x)*s>0
    return {status:win?'命中':'未中',end,x,y,win,pct:(y/x-1)*100}
  }
  function events(rows,warm) {
    const out=[]
    let old=warm
    for(const row of rows){
      const previous=old?.t+F===row.t?old:null
      for(let j=0;j<3;j++){
        const a=row.a[j],b=row.b[j]
        const orig=a && a!==previous?.a[j]?a:0
        const plus=b && b!==previous?.b[j]?b:0
        if(orig||plus)out.push({t:row.t,j,a:orig,b:plus,first:!previous,row})
      }
      old=row
    }
    return out
  }
  function summarize(list,prices,asof,mins,side=0) {
    const results=Array.from({length:3},()=>({a:empty(),b:empty()}))
    function empty(){return {calls:0,hit:0,n:0,pending:0,missing:0}}
    for(const ev of list){
      for(const k of ['a','b']){
        const s=ev[k]
        if(!s||(side&&s!==side))continue
        const v=results[ev.j][k]
        const o=outcome(prices,asof,ev.t,mins,s)
        v.calls++
        if(o.status==='待到期')v.pending++
        else if(o.status==='缺价')v.missing++
        else {v.n++;v.hit+=Number(o.win)}
      }
    }
    return results
  }
  // Append only observed decisions. Candle history can settle an older observation,
  // never manufacture an unseen call. Reject conflicting published closes.
  function append(book,sample) {
    const {row,at,bars}=sample
    const last=book.rows.at(-1)
    if(row.t%F||!(at>=row.t&&at<row.t+F)||row.t<last?.t)throw Error('收盘时间异常')
    if(last?.t===row.t&&['a','b'].some(k=>String(last[k])!==String(row[k])))throw Error('同一时点判断冲突')
    const prices=new Map(book.prices)
    for(const [t,c] of bars){
      if(!Number.isSafeInteger(t)||t%F||t>row.t||!(c>0&&Number.isFinite(c))||
        prices.has(t)&&prices.get(t)!==c) throw Error('已记录的价格出现冲突')
      prices.set(t,c)
    }
    if(prices.get(row.t)!==row.c)throw Error('当前收盘缺失')
    const min=row.t-30*86400000
    const rows=book.rows.filter(r=>r.t>=min)
    if(!last||row.t!==last.t)rows.push({...row,seen:at})
    return {rows,prices:[...prices].filter(p=>p[0]>=min-288*F).sort((a,b)=>a[0]-b[0])}
  }
  return {F,stamp,bySide,outcome,events,summarize,append}
})()
if(typeof module!=='undefined')module.exports=Compare
