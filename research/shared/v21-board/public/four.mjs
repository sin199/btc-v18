// Same execution windows for all four models. Returns on notional, in basis points.
export const versions=['V15','V16','V17','V21']
export const name=v=>v==='V17'?'V17.1':v
export const five=300000
export const historyKey = (r)=>r.version+'-'+r.t

export function summarize(rows,minutes,side,notional){
  if(![30,60].includes(minutes)||![-1,0,1].includes(side)||!(notional>0&&Number.isFinite(notional)))
    throw Error('对照设置无效')
  return versions.map(version=>{
    const list=rows.filter(r=>r.version===version&&(!side||r.side===side))
    const n=list.length
    const stats={version,list,n,long:0,short:0,win:0,right:0,gross:0,net:0,fees:0,funding:0,
      total:null,mean:null,worst:null}
    for(const r of list){
      const {net,gross,funding}=r['m'+minutes]
      if(![net,gross,funding].every(Number.isFinite))throw Error('回放金额缺失')
      if(r.side===1)stats.long++
      else stats.short++
      stats.win+=Number(net>0)
      stats.right+=Number(gross>0)
      stats.net+=net
      stats.gross+=gross
      stats.fees+=gross+funding-net
      stats.funding+=funding
      if(stats.worst===null||net<stats.worst)stats.worst=net
    }
    if(n){
      stats.total=stats.net*notional/10000
      stats.mean=stats.net/n
    }
    return stats
  })
}

export function validateLegacy(book,at=Date.now()){
  if(!Number.isFinite(book?.asOf)||Math.abs(book.asOf-at)>30000||Math.floor(at/five)!==Math.floor(book.asOf/five)||
     !(book.price>0&&Number.isFinite(book.price))||book.models?.length!==3)
    throw Error('币安数据未更新')
  const cut=Math.floor(book.asOf/five)*five
  for(const [i,r] of book.models.entries()){
    const step=i===1?3*five:five
    if(r.version!==versions[i]||![null,-1,0,1].includes(r.side)||
      r.t!==Math.floor(book.asOf/step)*step||typeof r.why!=='string')
      throw Error('判断时点不完整')
    if(r.side&&(!Number.isSafeInteger(r.signalTime)||r.signalTime>r.t||
       r.entryTime!==r.signalTime+five||(r.entry!=null&&(!Number.isFinite(r.entry)||r.entry<=0||r.entryTime+five>cut))))
      throw Error('入场时间或价格无效')
  }
  if(!book.models.some(r=>r.side!=null))throw Error('历史版本行情暂缺')
  return book
}

export async function loadLegacy(request=fetch){
  try{
    const {readLegacy}=await import('./legacy.mjs')
    const book=validateLegacy(await readLegacy(request))
    if(book.models.every(r=>r.side!=null))return book
    // Use a complete response if available, never splice together clock snapshots.
    try{return await serverBook(request,true)}catch{return book}
  }catch{return serverBook(request,false)}
}
async function serverBook(request,complete){
  const stop=new AbortController()
  const timer=setTimeout(()=>stop.abort(),22000)
  try{
    const r=await request('./api/legacy',{signal:stop.signal,cache:'no-store',redirect:'error'})
    if(!r.ok)throw Error('币安行情暂不可用')
    const book=validateLegacy(await r.json())
    if(complete&&book.models.some(x=>x.side==null))throw Error('判断不完整')
    return book
  }finally{clearTimeout(timer)}
}

export function live21(feed,p){
  if(!p||!feed)return null
  const bar=p.signal?feed.bn.recent.find(r=>r[0]===p.t+five):null
  return {version:'V21',t:p.t,side:p.signal,signalTime:p.signal?p.t:null,entry:bar?.[1]??null,
    entryTime:p.signal?p.t+five:null,due:p.t+96*five,signalPrice:p.bn.close,
    why:p.window==='midnight'?'本时段仅更新趋势':!p.trend?'双所趋势未确认':
        !p.chosen?'资金费方向未通过':!p.prior?'等待同段再次入选':'双所再次确认'}
}

// Instantaneous mark only, no funding included. Historical totals include paid rates.
export function netMark(entry,price,side){
  if(!(entry>0&&price>0&&[1,-1].includes(side)))return null
  const a=entry*(1+side*.0002),b=price*(1-side*.0002)
  return (side*10000*(b-a)-5*(a+b))/entry
}
