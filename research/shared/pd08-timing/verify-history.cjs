// Independent price-ratio and nearest-crossing verification. No primary scoring imports.
function verify(raw,primary,summary) {
  const expect=(v,why)=>{ if(!v) throw new Error(why) }
  const table=csv=>{
    const [header,...body]=csv.trimEnd().split('\n').map(l=>l.split(','))
    return body.map(values=>Object.fromEntries(header.map((k,i)=>[k,values[i]])))
  }
  const prices=new Map()
  for(const line of raw.trim().split('\n').slice(1)) {
    const [t,o,h,l,c,v]=line.split(',').map(Number)
    if(l>0 && h>=Math.max(c,o) && l<=Math.min(o,c) && v>0) prices.set(t,{o,h,l,c})
  }
  const days=table(primary), records=table(summary), F=300000
  const near=(a,b)=>expect(Number.isFinite(b) && a!=='' && Math.abs(Number(a)-b)<1e-8,'value '+a+' vs '+b)
  const known=(start,last)=>{
    for(let i=start;i<=last;i+=F) if(!prices.has(i)) return false
    return true
  }
  const shock=t=>{
    const u=prices.get(t).c/prices.get(t-12*F).c-1
    return Math.abs(u)>=.01-1e-12?Math.sign(u):0
  }
  // Scan independently for each direction; keep earliest wick and earliest expansion.
  function inspect(start) {
    const p=prices.get(start).c
    let pos=Infinity,neg=Infinity,exp=0
    for(let j=12;j>0;--j) {
      const t=start+j*F,a=prices.get(t)
      if(a.h/p-1>=.0025-1e-12) pos=t
      if(1-a.l/p>=.0025-1e-12) neg=t
      if(Math.abs(a.c/p-1)>=.005-1e-12) exp=Math.sign(a.c-p)
    }
    const side=pos===neg?0:pos<neg?1:-1
    return {at:Math.min(pos,neg),side,exp}
  }
  function state(p,t,sec) {
    if(sec>=90) return 'expired'
    if(!Number.isFinite(p.at)) return 'quiet'
    if(!p.side) return 'both'
    if(!p.exp) return 'small'
    if(p.side!==p.exp) return 'reversal'
    const limit=t+F+(600+sec)*1000
    return p.at>=limit?'early':p.at+F<limit?'fast':'uncertain'
  }
  function find(t) {
    const events=[]
    for(let e=t+12*F;e>=t+2*F;e-=F) {
      if(!known(e-24*F,e)) continue
      const dir=shock(e)
      if(!dir || Array.from({length:12},(_,k)=>shock(e-(k+1)*F)).includes(dir)) continue
      const end=prices.get(e).c
      if((end/prices.get(t).c-1)*dir<.0075-1e-12 || (end/prices.get(t+2*F).o-1)*dir<.005-1e-12) continue
      const p=inspect(e-12*F)
      if(dir===p.side && dir===p.exp) events.unshift(p)
    }
    return events
  }
  const common=new Map()
  expect(days.length===4050 && records.length===54,'shape')
  const seen=new Set()
  for(const r of days) {
    const t=+r.decision-F
    expect(!seen.has(t),'duplicated')
    seen.add(t)
    const year=+r.year,midnight=Date.parse(r.date+'T00:00Z')
    // All evaluation days start after March DST switch. Fall change is first Sunday in November.
    const nov=Date.UTC(year,10,1)
    const switchDay=nov+((7-new Date(nov).getUTCDay())%7)*86400000
    expect(midnight>=Date.UTC(year,2,21)&&midnight<=Date.UTC(year,11,15)&&[8,9,10].includes(+r.hour),'date')
    expect(midnight+(+r.hour+(midnight>=switchDay?5:4))*3600000+600000===+r.decision,'local clock')
    const valid=known(t-12*F,t+12*F)
    common.set(r.date,valid && common.get(r.date)!==false)
    expect(valid===!!+r.valid,'window completeness')
    if(!valid) continue
    const p=inspect(t),events=find(t)
    const s=Math.sign(prices.get(t-12*F).c/prices.get(t).c-1)
    near(r.signal,s)
    for(const sec of [0,15,89,90]) {
      const status=state(p,t,sec),y=status==='early'?p.side:0
      const event=events.find(a=>state(a,t,sec)==='early')?.side??0
      if(sec===0||sec===15){
        expect(r['state'+sec]===status,'status')
        near(r['event'+sec],event)
        near(r['y'+sec],y)
      }
      r['e'+sec]=event
      r['w'+sec]=y
    }
    if(!s) continue
    for(const lag of [0,5,10]){
      const ratio=prices.get(t+12*F).c/prices.get(t+F+lag*60000).o-1
      near(r['right'+lag],Number(s*ratio>0))
      for(const [name,fees,cross] of [['raw',0,0],['net',7,.001],['stress',15,.005]]) {
        near(r[name+lag],s*ratio*(10000+cross)-(2+ratio)*fees)
      }
    }
  }
  for(const r of days) expect(common.get(r.date)===!!+r.common,'pairing')
  for(const a of records) {
    const g=days.filter(x=>+x.common && a.hour===x.hour && (a.year==='all'||x.year===a.year))
    const s=+a.side,subset=g.filter(x=>+x.signal && (!s||+x.signal===s))
    near(a.days,g.length)
    near(a.calls,subset.length)
    near(a.fast,subset.filter(x=>x.state15==='fast').length)
    for(const sec of [0,15,89,90]) for(const [k,type] of [['y','w'],['event','e']]) {
      const v=type+sec,name=k+sec
      const set=g.filter(x=>x[v] && (!s || x[v]===s))
      near(a[name],set.length)
      near(a[name+'Hit'],set.filter(x=>+x.signal===x[v]).length)
      near(a[name+'Miss'],set.filter(x=>+x.signal!==x[v]).length)
      near(a[name+'Trend'],set.filter(x=>-x.signal===x[v]).length)
    }
    for(const lag of [0,5,10]) for(const name of ['right','net','stress','raw']){
      const key=name+lag
      near(a[key],subset.reduce((sum,x)=>sum+Number(x[key]),0)/subset.length)
    }
  }
  return {status:'PASS',windows:days.length,commonDays:[...common.values()].filter(Boolean).length,
    excluded:[...common.keys()].filter(k=>!common.get(k)),groups:records.length}
}
if(typeof require!=='undefined' && require.main===module) {
  const fs=require('node:fs'),z=require('node:zlib'),path=require('node:path')
  const read=f=>fs.readFileSync(path.join(__dirname,f))
  const data=z.gunzipSync(read('archive/ny.csv.gz')).toString('utf8')
  console.log(verify(data,read('history-js/primary.csv').toString(),read('history-js/summary.csv').toString()))
}
