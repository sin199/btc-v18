'use strict'
function score(read=disk){
  const get=f=>parse(read(f)), calls=get('pd11-direct/calls.csv')
  const outcomes=get('pd10-expansion/results/ledger.csv')
  const minutes=get('pd10-expansion/prices/bars.csv.gz')
  const key=r=>r.venue+'-'+r.t
  const labels=new Map(outcomes.map(x=>[key(x),x]))
  const bars=new Map()
  for(const b of minutes){
    const id=b.venue+'-'+b.bar_ms
    if(!bars.has(id))bars.set(id,[])
    bars.get(id).push(b)
  }
  const ny=get('pd09-ny/results/ledger.csv')
  const pool=get('pd08-timing/results/market.csv').filter(x=>x.policy==='NY')
  const jan=get('pd09-ny/follow/winter.csv').filter(x=>x.year>=2025)
  const raw=get('pd09-ny/winter/bars.csv.gz')
  const w=new Map(raw.map(x=>[x.t,x]))
  const byTime=new Map(jan.map(x=>[x.decision_ms,x]))
  ok(calls.length===289 && labels.size===247 && ny.length===1079 && pool.length===2016 && minutes.length===14820)
  const ledger=calls.map(r=>{
    const winter=r.venue==='winter'
    const a=winter?byTime.get(r.t):labels.get(key(r))
    ok(a.wick===r.wick)
    const s=r.wick
    const d={...r,year:new Date(r.t).getUTCFullYear(),trend:a.trend,market:a.market,
      y:winter?a.y:a.y15,coarse:winter?a.y:a.coarse,state:winter?a.state:a.state15,
      expand:winter?null:a.full_send}
    d.right=+(d.y===s)
    if(!winter)for(const sec of [0,15,89,90]) d['delay'+sec]=a['y'+sec]
    const q=winter?Array.from({length:12},(_,i)=>w.get(r.t+i*F)):bars.get(key(r))
    ok(q.length===(winter?12:60)&&q.every((z,i)=>z.t===r.t+i*(winter?F:60000)&&z.l>0&&z.l<=Math.min(z.o,z.c)&&z.h>=Math.max(z.o,z.c)))
    for(const lag of winter?[5,10]:[1,2,5,10]){
      const x=q[winter?lag/5:lag].o, z=q.at(-1).c
      d['gross'+lag]=1e4*s*(z/x-1)
      for(const [k,fee,slip] of [['net',5,2],['stress',10,5]]){
        const entry=x*(1+s*slip/1e4), exit=z*(1-s*slip/1e4)
        const net=(s*10000*(exit-entry)-fee*(entry+exit))/x
        d[k+lag]=net
        if(!winter)ok(Math.abs(a[k+lag]-net)<1e-7)
      }
    }
    return d
  })
  const result=[]
  function compare(name,a,events,universe,winter=false){
    for(const s of [0,...sides]){
      const sub=a.filter(r=>!s||r.wick===s)
      const count=(rows,f)=>rows.filter(f).length
      const total=count(events,x=>s?x===s:x!==0)
      const market=winter?null:count(universe,x=>!s||x.side===s)
      for(const rule of (winter?['original','direct']:['original','expand','direct'])){
        const keep=x=>rule==='original'||(rule==='expand'?x.expand:x.send)===1
        const d=sub.filter(keep), n=d.length
        const right=count(d,x=>x.right), wrong=count(d,x=>x.y===-x.wick)
        const strata=new Map()
        for(const r of sub){
          const k=[r.venue,r.year,r.wick].join('/')
          if(!strata.has(k))strata.set(k,[])
          strata.get(k).push(r)
        }
        const random=f=>sum([...strata.values()].map(g=>count(g,keep)*avg(g.map(f))))
        const hit=count(d,x=>x.wick===x.market)
        const row={name,side:s,rule,n,right,wrong,early:right+wrong,perAlert:n?right/n:null,
          conditional:right+wrong?right/(right+wrong):null,randomRight:random(x=>x.right),
          trend:count(d,x=>x.y!==0&&x.trend===x.y),reverse:count(d,x=>x.y!==0&&-x.trend===x.y),
          long:count(d,x=>x.y===1),short:count(d,x=>x.y===-1),coarseRight:count(d,x=>x.coarse===x.wick),
          events:total,miss:total-right,market,marketRight:winter?null:hit,marketMiss:winter?null:market-hit,
          randomNet5:n?random(x=>x.net5)/n:null}
        for(const k of ['fast','small','quiet','reversal','uncertain','both'])row[k]=count(d,x=>x.state===k)
        ok(right+wrong+row.fast+row.small+row.quiet+row.reversal+row.uncertain+row.both===n)
        for(const sec of [0,15,89,90])row['hit'+sec]=winter?null:count(d,x=>x['delay'+sec]===x.wick)
        for(const lag of [1,2,5,10]){
          for(const k of ['gross','net','stress'])row[k+lag]=winter&&lag<5?null:avg(d.map(x=>x[k+lag]))
        }
        result.push(row)
      }
    }
  }
  const main=ledger.filter(r=>r.venue!=='winter')
  compare('both',main,ny.map(x=>x.minute),pool)
  for(const v of ['bn','okx'])for(const year of [2025,2026]){
    const match=x=>x.venue===v&&x.start===(year-1)+'-12-16'
    compare(v+year,main.filter(x=>x.venue===v&&x.year===year),ny.filter(match).map(x=>x.minute),pool.filter(match))
  }
  compare('winter',ledger.filter(r=>r.venue==='winter'),jan.map(x=>x.y),null,true)
  let seed=1111
  const draw=()=>Math.floor(((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296)*39)
  const blocks=Array.from({length:78},()=>[0,0,0,0])
  for(const r of main){
    const j=(r.year-2025)*39+Math.floor((r.t-Date.UTC(r.year,2,21))/604800000)
    const b=blocks[j]
    b[0]++; b[1]+=r.right; b[2]+=r.send; b[3]+=r.send*r.right
  }
  const reps=[]
  for(let i=0;i<10000;i++){
    const a=[0,0,0,0]
    for(let j=0;j<78;j++){
      const b=blocks[draw()+(j>=39?39:0)]
      for(let k=0;k<4;k++)a[k]+=b[k]
    }
    ok(a[2]>0)
    reps.push(a[3]/a[2]-a[1]/a[0])
  }
  reps.sort((a,b)=>a-b)
  const pct=p=>{const q=9999*p,i=Math.floor(q);return reps[i]+(q-i)*(reps[i+1]-reps[i])}
  return {result,ledger,interval:[pct(.025),pct(.975)]}
}
if(typeof module!=='undefined'){
  var {disk,csv,parse,ok,sum,avg,sides,F}=require('./predict.cjs')
  module.exports={score}
  if(require.main===module){
    const a=score()
    if(process.argv[2]==='interval') console.log(a.interval)
    else process.stdout.write(csv(process.argv[2]==='ledger'?a.ledger:a.result))
  }
}
