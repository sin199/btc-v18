'use strict'
const {disk,ok,parse,csv,direction,F,mean,sum}=require('./fit.cjs')
const rules=['wick','single','joint','trend','reverse','long','short','adjusted','pd11']
const key=r=>r.venue+':'+r.t, count=(g,f)=>g.filter(f).length
function intervals(g){
  const weeks=Array.from({length:78},()=>[0,0,0])
  for(const r of g){
    const i=(r.year-2025)*39+Math.floor((r.t-Date.UTC(r.year,2,21))/604800000)
    const a=weeks[i]
    const good=k=>+(r[k]===r.target5)
    a[0]++;a[1]+=good('joint')-good('wick');a[2]+=good('joint')-good('single')
  }
  let seed=1212
  const diffs=[[],[]]
  for(let j=0;j<10000;j++){
    const a=[0,0,0]
    for(let i=0;i<78;i++){
      seed=(Math.imul(seed,1664525)+1013904223)>>>0
      const b=weeks[(i>=39?39:0)+Math.floor(seed*39/4294967296)]
      for(let m=0;m<3;m++)a[m]+=b[m]
    }
    for(let m=0;m<2;m++)diffs[m].push(a[m+1]/a[0])
  }
  return diffs.map((a,i)=>{
    a.sort((u,v)=>u-v)
    const q=p=>{const x=p*9999,j=Math.floor(x);return a[j]+(a[j+1]-a[j])*(x-j)}
    return {baseline:i?'single':'wick',delta:sum(weeks.map(v=>v[1+i]))/g.length,low:q(.0125),high:q(.9875)}
  })
}
function score(read=disk){
  const rows=f=>parse(read(f))
  const frozen=rows('pd12-persistence/frozen.csv')
  const map=f=>new Map(rows(f).map(x=>[key(x),x]))
  const adjusted=map('pd12-persistence/adjusted.csv')
  const old=map('pd10-expansion/results/ledger.csv'), prior=map('pd11-direct/calls.csv')
  const grid=rows('pd09-ny/results/ledger.csv')
  const market=rows('pd08-timing/results/market.csv').filter(r=>r.policy==='NY')
  const paths=new Map()
  for(const r of rows('pd10-expansion/prices/bars.csv.gz')){
    const k=r.venue+':'+r.bar_ms
    if(!paths.has(k))paths.set(k,[])
    paths.get(k).push(r)
  }
  ok(paths.size===247&&old.size===247&&new Set(frozen.map(key)).size===247&&grid.length===1079&&market.length===2016)
  const ledger=frozen.map(r=>{
    const k=key(r), q=paths.get(k), o=old.get(k)
    ok(o.wick===r.wick&&o.trend===r.trend&&q.length===60&&q.every((b,i)=>b.t===r.t+60000*i&&b.l>0&&
      b.l<=Math.min(b.o,b.c)&&Math.max(b.o,b.c)<=b.h))
    const z={...r,year:new Date(r.t).getUTCFullYear(),reverse:-r.trend,long:1,short:-1,
      adjusted:adjusted.get(k).adjusted,pd11:prior.get(k).send*r.wick,first:o.y15,market:o.market}
    ok(r.trend!==0)
    const blocks=[]
    for(let i=0;i<60;i+=5){
      const part=q.slice(i,i+5)
      blocks.push({t:q[i].t,h:Math.max(...part.map(b=>b.h)),l:Math.min(...part.map(b=>b.l)),c:q[i+4].c})
    }
    const coarse=direction(blocks.slice(1),q[5].o,q[5].t)
    z.coarse=coarse===o.coarse?coarse:0
    for(const lag of [1,2,5,10]){
      const second=direction(q.slice(lag),q[lag].o,q[lag].t)
      z['later'+lag]=second
      z['target'+lag]=o.y15===second?second:0
      z['move'+lag]=q.at(-1).c/q[lag].o-1
    }
    for(const sec of [0,15,89,90])z['recv'+sec]=o['y'+sec]===z.later5?z.later5:0
    return z
  })
  const summary=[]
  function calc(group,g,ny,events){
    for(const rule of rules)for(const side of [0,1,-1]){
      const relevant=x=>side?x===side:x!==0
      const d=g.filter(x=>relevant(x[rule]))
      const hit=k=>count(d,x=>x[k]===x[rule])
      const eligible=count(g,x=>relevant(x.target5)),right=hit('target5')
      const record={group,rule,side,n:d.length,eligible,right,miss:eligible-right,
        wrong:count(d,x=>x.target5===-x[rule]),firstRight:hit('first'),
        nyMiss:count(ny,x=>relevant(x.minute))-hit('first'),
        marketRight:hit('market'),marketMiss:count(events,x=>relevant(x.side))-hit('market'),
        coarseRight:hit('coarse'),laterRight:hit('later5'),
        recovered:count(d,x=>x[rule]===x.target5&&x.wick!==x.target5),
        lost:count(g,x=>relevant(x.target5)&&x.wick===x.target5&&x[rule]!==x.target5)}
      for(const sec of [0,15,89,90])record['recv'+sec]=hit('recv'+sec)
      for(const lag of [1,2,5,10]){
        record['right'+lag]=hit('target'+lag)
        record['gross'+lag]=mean(d.map(x=>10000*x[rule]*x['move'+lag]))
        for(const [name,fee,slip] of [['net',5,2],['stress',10,5]]){
          record[name+lag]=mean(d.map(x=>{
            const s=x[rule],a=1+s*slip/10000,b=(1+x['move'+lag])*(1-s*slip/10000)
            return s*10000*(b-a)-fee*(a+b)
          }))
        }
      }
      summary.push(record)
    }
  }
  calc('all',ledger,grid,market)
  for(const venue of ['bn','okx'])for(const year of [2025,2026]){
    const match=r=>r.venue===venue&&r.start===(year-1)+'-12-16'
    calc(venue+year,ledger.filter(r=>r.venue===venue&&r.year===year),grid.filter(match),market.filter(match))
  }
  return {ledger,summary,intervals:intervals(ledger)}
}
module.exports={score}
if(require.main===module) process.stdout.write(csv(score()[process.argv[2]||'summary']))
