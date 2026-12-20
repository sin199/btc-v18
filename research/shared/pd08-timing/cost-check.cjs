function costs(primary,ledger,weekday,original,early,bn,okx) {
  const assert=(ok,note)=>{if(!ok)throw Error(note)}
  const table=t=>{
    const [head,...lines]=t.trim().split('\n'), keys=head.split(',')
    return lines.map(l=>{const a=l.split(',');return Object.fromEntries(keys.map((k,i)=>[k,a[i]]))})
  }
  const same=(a,b)=>assert(Math.abs(Number(a)-Number(b))<1e-8,'mismatch '+a+' vs '+b)
  const days=table(primary).filter(x=>x.hour==='9'&& +x.common)
  const listed=table(ledger).filter(x=>x.policy==='NY')
  const wd=table(weekday)
  const archived=table(original).filter(x=>x.policy==='NY'&&x.rule==='reverse'&&x.lag==='5'&&x.side==='0')
  const F=300000
  const rowAt=new Map()
  const key=(v,t)=>v+'|'+t
  const need=new Set()
  for (const r of listed) for(let i=-12;i<=12;i++) need.add(key(r.venue,+r.decision_ms+(i-1)*F))
  let sourceCount=0
  const keep=(v,t,a)=>{
    sourceCount++
    if(!need.has(key(v,t)))return
    if(rowAt.has(key(v,t)))throw Error('duplicate')
    rowAt.set(key(v,t),a)
  }
  for(const line of early.trim().split('\n').slice(1)){
    const [t,o,h,l,c,v,q,k]=line.split(',')
    keep(k,+t,[+o,+h,+l,+c,+v])
  }
  for(const [v,bytes,width] of [['bn',bn,10],['okx',okx,9]]){
    const data=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
    assert(data.byteLength===105120*8*width,'length')
    for(let i=0;i<105120;i++){
      const n=j=>data.getFloat64((i*width+j)*8,true)
      keep(v,n(0),[n(1),n(2),n(3),n(4),n(5)])
    }
  }
  assert(sourceCount===420480&&rowAt.size===need.size,'market row count')
  const observations=[]
  for(const r of listed) {
    const t=+r.decision_ms-F
    const b=j=>rowAt.get(key(r.venue,t+j*F))
    const sign=Math.sign(b(-12)[3]-b(0)[3])
    same(sign,r.reverse)
    const valid=Array.from({length:13},(_,n)=>b(n)).every(a=>a[4]>0)
    let y=0
    if(valid){
      let first=0,at=0,end=0
      const p=Math.round(b(0)[3]*100)
      for(let i=1;i<=12;i++){
        const [,max,min,c]=b(i)
        const u=Math.round(max*100)*400>=401*p,d=Math.round(min*100)*400<=399*p
        if(!at&&(u||d)){at=i;first=Number(u)-Number(d)}
        const diff=Math.round(c*100)-p
        if(end===0&&Math.abs(diff)*200>=p)end=Math.sign(diff)
      }
      if(at>=4&&first===end)y=first
    }
    same(r.y,y)
    const move=b(12)[3]/b(2)[0]-1
    assert(b(2)[4]>0&&b(12)[4]>0&&sign!==0,'settlement')
    observations.push({v:r.venue,t:+r.decision_ms,s:sign,y,e:+r.event_y,raw:sign*move*10000,
           ok:+(sign*move>0),net:sign*move*10000.001-7*(2+move),stress:sign*move*10000.005-15*(2+move)})
  }
  assert(archived.length===4,'reference groups')
  for(const a of archived){
    const g=observations.filter(x=>x.v===a.venue&&new Date(x.t).getUTCFullYear()===Number(a.start.slice(0,4))+1)
    same(g.length,a.n)
    same(g.reduce((sum,x)=>sum+x.ok,0),a.correct)
    for(const k of ['raw','net','stress'])same(g.reduce((sum,x)=>sum+x[k],0)/g.length,a[k==='raw'?'gross':k])
  }
  for(const x of days)observations.push({v:'bn',t:+x.decision,s:+x.signal,y:+x.y15,e:+x.event15,
    ok:+x.right5,net:+x.net5,raw:+x.raw5,stress:+x.stress5})
  const out=[['venue','year','part','alerts','calls','right','gross','net','stress','pass']]
  for(const a of wd){
    const g=observations.filter(r=>r.v===a.venue&&new Date(r.t).getUTCFullYear()===+a.year)
    const weekend=g.filter(x=>(Math.floor(x.t/86400000)+3)%7>=5)
    const part=a.part==='all'?g:a.part==='weekend'?weekend:g.filter(x=>!weekend.includes(x))
    same(part.length,a.n)
    for(const k of ['y','e']){
      const events=part.filter(x=>x[k])
      same(events.length,a[k])
      same(events.filter(x=>x.s*x[k]>0).length,a[k+'Reverse'])
      same(events.filter(x=>x.s*x[k]<0).length,a[k+'Trend'])
      same(events.filter(x=>x[k]===1).length,a[k+'Long'])
      same(events.filter(x=>x[k]===-1).length,a[k+'Short'])
      same(events.filter(x=>x.s===x[k]&&x.s>0).length,a[k+'UpRight'])
      same(events.filter(x=>x.s===x[k]&&x.s<0).length,a[k+'DownRight'])
    }
    if(a.part==='weekdays'){
      const n=k=>g.filter(x=>x[k]).length
      const missed=k=>weekend.filter(x=>x[k]).length
      const correct=set=>set.filter(x=>x.y*x.s>0).length
      const pass=5*weekend.length>=g.length&&n('y')&&n('e')&&10*missed('y')<=n('y')&&10*missed('e')<=n('e')&&correct(part)*g.length>correct(g)*part.length
      same(+!!pass,a.pass)
    }
    const trades=part.filter(x=>x.s!==0)
    const sum=k=>trades.reduce((acc,x)=>acc+x[k],0)
    if(a.net5!=='')same(a.net5,sum('net')/trades.length)
    out.push([a.venue,a.year,a.part,part.length,trades.length,sum('ok'),...['raw','net','stress'].map(k=>sum(k)/trades.length),a.pass])
  }
  return out.map(a=>a.join(',')).join('\n')+'\n'
}
if(typeof require!=='undefined'&&require.main===module) {
  const fs=require('node:fs'),z=require('node:zlib'),crypto=require('node:crypto')
  const read=f=>fs.readFileSync(require('node:path').join(__dirname,f))
  const src=(name,expected)=>{
    const buf=read(name)
    if(crypto.createHash('sha256').update(buf).digest('hex')!==expected)throw Error('hash '+name)
    return buf
  }
  process.stdout.write(costs(...['history-js/primary.csv','results/ledger.csv','history-js/weekday.csv','results/costs.csv'].map(p=>read(p).toString()),
    z.gunzipSync(src('../w11-expansion/inputs/earlier.csv.gz','0b9cd73fb4eb80d71726777cd34c5a6132e6ca82be8e538dd4aa663ccb4bb13e')).toString(),
    src('../../binance.bin','b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f'),src('../../okx.bin','5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82')))
}
