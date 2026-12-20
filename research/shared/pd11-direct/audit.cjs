'use strict'
// No model or scoring imports. Audit archived training and winter bars, re-fit by gradient descent.
function audit(read){
  function assert(x,n='mismatch'){if(!x)throw Error(String(n))}
  const near=(a,b,e=1e-8)=>assert(Math.abs(a-b)<e,[a,b])
  const rows=file=>{
    const [header,...r]=read(file).trim().split(/\r?\n/)
    const k=header.split(',')
    return r.map(line=>{
      const d={},parts=line.split(',')
      k.forEach((s,i)=>d[s]=parts[i]!==''&&!isNaN(+parts[i])?+parts[i]:parts[i])
      return d
    })
  }
  const table=f=>new Map(rows(f).map(x=>[x.t,x]))
  const A=table('pd08-timing/archive/ny.csv.gz'), W=table('pd09-ny/winter/bars.csv.gz')
  const clock=rows('pd08-timing/history-js/primary.csv').filter(x=>x.common===1&&x.hour===9)
  const features=['rv','weekend','compression','flow','depth']
  function extract(b,t) {
    const a=Array.from({length:16},(_,i)=>b.get(t-300000*(i+1)))
    assert(a.every(x=>x.v>0))
    const old=a.slice(3,15),p=a[0].c
    const top=Math.max(...old.map(x=>x.h)),bot=Math.min(...old.map(x=>x.l))
    const s=Number(p>bot&&a.slice(0,3).some(x=>x.l<bot))-Number(p<top&&a.slice(0,3).some(x=>x.h>top))
    if(!s)return {s}
    let short=0,long=0,rv=0,q=0,v=0
    for(let i=0;i<15;i++){
      const r=(Math.log(a[i].c)-Math.log(a[i+1].c))**2
      if(i<12)rv+=r
      if(i<3){short+=r;q+=a[i].v}else{long+=r;v+=a[i].v}
    }
    return {s,x:[.5*Math.log(rv),+((Math.floor(t/86400000)+3)%7>=5),.5*Math.log(4*short/long),
      Math.log(4*q/v),(s===1?p-bot:top-p)/(top-bot)]}
  }
  function early(a,p,step,minSeconds){
    const first=a.findIndex(z=>z.h>=p*(1.0025-1e-12)||z.l<=p*(.9975+1e-12))
    if(first<0||first*step<minSeconds)return 0
    const h=a[first]
    const s=Number(h.h>=p*(1.0025-1e-12))-Number(h.l<=p*(.9975+1e-12))
    const z=a.find(z=>((z.t+step*1000)%300000===0)&&Math.abs(z.c-p)>=p*(.005-1e-12))
    return z&&s===Math.sign(z.c-p)?s:0
  }
  const window=(b,t)=>Array.from({length:12},(_,i)=>b.get(t+300000*i))
  const training=table('pd10-expansion/frozen/history.csv'), data=[]
  for(const a of clock){
    const t=a.decision,{s,x}=extract(A,t)
    const y=early(window(A,t),A.get(t-300000).c,300,615)
    assert(y===a.y15,t)
    if(!s)continue
    const old=training.get(t)
    assert(old.wick===s)
    x.forEach((v,j)=>near(v,old[features[j]]))
    data.push({x,s,y:Number(y===s)})
  }
  assert(data.length===345&&clock.length===1349)
  const fits={},trainingCounts=[]
  for(const s of [1,-1]){
    const d=data.filter(z=>z.s===s),n=d.length
    trainingCounts.push([s,n,d.filter(z=>z.y).length])
    const mean=fn=>d.reduce((a,z)=>a+fn(z)/n,0)
    const m=features.map((_,i)=>mean(z=>z.x[i]))
    const sd=m.map((v,i)=>Math.sqrt(mean(z=>(z.x[i]-v)**2)))
    const scale=x=>[1,...x.map((a,i)=>Math.min(5,Math.max(-5,(a-m[i])/sd[i])))]
    const X=d.map(z=>scale(z.x)),w=Array(6).fill(0)
    const prob=x=>1/(1+Math.exp(-w.reduce((a,v,i)=>a+v*x[i],0)))
    let step=0
    for(;step<5000;step++){
      const g=w.map((x,j)=>j?x/10:0)
      for(let i=0;i<n;i++){
        const v=(prob(X[i])-d[i].y)/n
        for(let j=0;j<6;j++)g[j]+=v*X[i][j]
      }
      if(Math.max(...g.map(Math.abs))<1e-12)break
      for(let j=0;j<6;j++)w[j]-=.8*g[j]
    }
    assert(step<5000)
    const cut=X.map(prob).sort((x,y)=>x-y)[Math.floor(n/5)]
    fits[s]=x=>[prob(scale(x)),cut]
  }
  const grid=rows('pd09-ny/results/ledger.csv')
  const old=new Map(grid.map(x=>[x.venue+x.decision_ms,x]))
  const main=new Map(rows('pd10-expansion/frozen/calls.csv').map(x=>[x.venue+x.t,x]))
  const mkt=rows('pd08-timing/results/market.csv').filter(x=>x.policy==='NY')
  const prices=new Map()
  for(const x of rows('pd10-expansion/prices/bars.csv.gz')){
    const k=x.venue+x.bar_ms
    if(!prices.has(k))prices.set(k,[])
    prices.get(k).push(x)
  }
  const ledger=rows('pd11-direct/ledger.csv'), calls=rows('pd11-direct/calls.csv')
  const carry=rows('pd10-expansion/runway.csv')
  let maxDiff=0,priced=0
  const reanchor=[]
  assert(calls.length===289&&ledger.length===calls.length&&prices.size===247)
  for(const [i,r] of ledger.entries()){
    for(const k of Object.keys(calls[i]))assert(calls[i][k]===r[k])
    const id=r.venue+r.t,win=r.venue==='winter',c=main.get(id)
    const {s,x}=win?extract(W,r.t):{s:c.wick,x:features.map(k=>c[k])}
    const [p,cut]=fits[s](x)
    maxDiff=Math.max(maxDiff,Math.abs(p-r.p),Math.abs(cut-r.cut))
    assert(r.wick===s&&r.send===Number(p>=cut)&&r.right===+(r.y===s))
    const q=win?window(W,r.t):prices.get(id)
    if(win)assert(r.y===early(q,W.get(r.t-300000).c,300,615))
    else{
      const z=old.get(id)
      assert(z.minute===r.y&&z.refined===r.state&&r.coarse===z.y&&z.wick===s)
      const event=mkt.find(a=>a.venue===z.venue&&a.start===z.start&&a.matched===z.i)
      assert(r.market===(event?event.side:0))
      assert(q.length===60&&q.every((a,j)=>a.t===r.t+j*60000))
      assert(r.delay90===0&&r.delay15===r.y)
      if(r.right){
        const path=carry.find(a=>a.venue===r.venue&&a.t===r.t&&a.lag===1)
        assert(path.first_min>=11&&r.delay89===(path.first_min>=12?s:0))
      }
      // Post hoc: keep the decision time fixed but restart both barriers and lead at an executable open.
      for(const lag of [1,2,5,10]){
        const y=early(q.slice(lag),q[lag].o,60,600)
        reanchor.push({s,lag,send:r.send,original:r.right,y})
      }
    }
    for(const lag of win?[5,10]:[1,2,5,10]){
      const z=q.at(-1).c/q[win?lag/5:lag].o-1
      near(z*s*1e4,r['gross'+lag])
      near(z*s*10000.001-7*(2+z),r['net'+lag])
      near(z*s*10000.005-15*(2+z),r['stress'+lag])
      priced++
    }
  }
  assert(maxDiff<1e-8)
  const stats=rows('pd11-direct/summary.csv')
  const winter=rows('pd09-ny/follow/winter.csv').filter(z=>z.year>=2025)
  const count=(a,f)=>a.reduce((n,x)=>n+Number(f(x)),0)
  for(const r of stats.filter(x=>x.rule==='direct')){
    const block=(v,y)=>r.name==='both'?v!=='winter':r.name==='winter'?v==='winter':r.name===v+y
    const group=ledger.filter(z=>block(z.venue,z.year)&&(!r.side||z.wick===r.side))
    const d=group.filter(z=>z.send)
    const events=r.name==='winter'?winter.map(z=>z.y):grid.filter(z=>block(z.venue,1+Number(z.start.slice(0,4)))).map(z=>z.minute)
    assert(count(events,y=>r.side?y===r.side:y!==0)===r.right+r.miss)
    assert(d.length===r.n&&count(d,z=>z.y===z.wick)===r.right&&count(d,z=>z.y===-z.wick)===r.wrong)
    if(r.name!=='winter'){
      const E=mkt.filter(x=>block(x.venue,1+Number(x.start.slice(0,4)))&&(!r.side||x.side===r.side))
      assert(E.length-count(d,z=>z.wick===z.market)===r.marketMiss)
    }
    near(d.reduce((n,z)=>n+z.net5,0)/r.n,r.net5)
    near(d.reduce((n,z)=>{
      const pool=group.filter(p=>p.venue===z.venue&&p.year===z.year&&p.wick===z.wick)
      return n+count(pool,p=>p.y===p.wick)/pool.length
    },0),r.randomRight)
  }
  let seed=1111n
  const blocks=Array.from({length:78},()=>[])
  for(const r of ledger.filter(x=>x.venue!=='winter')){
    const day=Math.floor(r.t/86400000)-Date.UTC(r.year,2,21)/86400000
    blocks[39*(r.year-2025)+Math.floor(day/7)].push(r)
  }
  const diff=[]
  for(let trial=0;trial<10000;trial++){
    let n=0,k=0,full=0,part=0
    for(const start of [0,39])for(let j=0;j<39;j++){
      seed=(1664525n*seed+1013904223n)%4294967296n
      for(const r of blocks[start+Number(39n*seed/4294967296n)]){
        n++;full+=r.right
        if(r.send){k++;part+=r.right}
      }
    }
    diff.push(part/k-full/n)
  }
  diff.sort((a,b)=>a-b)
  const ci=[.025*diff[249]+.975*diff[250],.975*diff[9749]+.025*diff[9750]]
  const paths=[]
  for(const lag of [1,2,5,10])for(const side of [0,1,-1])for(const gated of [0,1]){
    const g=reanchor.filter(z=>z.lag===lag&&(!side||z.s===side)&&(!gated||z.send))
    const hit=count(g,z=>z.s===z.y), kept=count(g,z=>z.original&&z.s===z.y)
    paths.push({lag,side,gated,n:g.length,early:count(g,z=>z.y!==0),hit,kept,newHits:hit-kept})
  }
  return {trainingCounts,forecasts:ledger.length,pricesChecked:priced,maxDiff:Number(maxDiff.toPrecision(3)),ci,paths}
}
if(typeof module!=='undefined'){
  module.exports={audit}
  if(require.main===module) console.log(JSON.stringify(audit(require('./predict.cjs').disk),null,2))
}
