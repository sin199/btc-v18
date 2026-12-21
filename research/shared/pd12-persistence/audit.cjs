'use strict'
// Independent feature and label construction, first-order solver, first-touch clock and accounting.
function audit(read){
  const must=(b,why='check failed')=>{if(!b)throw Error(String(why))}
  const close=(a,b)=>must(Math.abs(a-b)<1e-8,[a,b])
  function get(f){
    const [head,...lines]=read(f).trim().split(/\r?\n/),fields=head.split(',')
    return lines.map(l=>{
      const obj={}
      l.split(',').forEach((x,i)=>obj[fields[i]]=x!==''&&isFinite(x)?+x:x)
      return obj
    })
  }
  const sum=a=>a.reduce((u,v)=>u+v,0)
  const day=86400000, F=300000, labels=['ret60','ret15','position','range','volume','weekend','above_back','below_back']
  const A=new Map(get('pd08-timing/archive/ny.csv.gz').map(b=>[b.t,b]))
  function checkPath(b,ref,min,unit){
    let touch=null,move=0
    for(const [i,r] of b.entries()){
      const up=r.h>=ref*(1.0025-1e-12),dn=r.l<=ref*(.9975+1e-12)
      if(touch===null&&(up||dn))touch=i*unit<min?0:Number(up)-Number(dn)
      if(!move&&(r.t+unit)%F===0){
        if(Math.abs(r.c-ref)>=ref*(.005-1e-12))move=r.c>ref?1:-1
      }
    }
    return touch===move?move:0
  }
  const train=[]
  for(const h of get('pd08-timing/history-js/primary.csv')){
    if(!h.common||h.hour!==9)continue
    const t=h.decision, b=Array.from({length:16},(_,j)=>A.get(t-(j+1)*F))
    const future=Array.from({length:12},(_,j)=>A.get(t+j*F))
    const single=checkPath(future,b[0].c,615000,F)
    must(single===h.y15)
    const later=checkPath(future.slice(1),future[1].o,600000,F)
    const high=x=>Math.max(...x.map(z=>z.h)),low=x=>Math.min(...x.map(z=>z.l))
    const u=high(b.slice(0,12)),l=low(b.slice(0,12)),p=b[0].c
    const past=b.slice(3,15),now=b.slice(0,3)
    const norm=Math.sqrt(sum(b.slice(0,12).map((z,j)=>Math.log(z.c/b[j+1].c)**2)))||1
    const x=[Math.log(p/b[12].c)/norm,Math.log(p/b[3].c)/norm,(p-l)/(u-l),(u-l)/p,
      4*sum(now.map(z=>z.v))/sum(past.map(z=>z.v)),+((Math.floor(t/day)+3)%7>=5),
      +(p<high(past)&&high(now)>high(past)),+(p>low(past)&&low(now)<low(past))]
    train.push({x,t,single,joint:single===later?later:0})
  }
  const N=train.length
  const mu=labels.map((_,i)=>sum(train.map(r=>r.x[i]))/N)
  const sd=mu.map((m,i)=>Math.sqrt(sum(train.map(r=>(r.x[i]-m)**2))/N))
  function std(x){return [1,...x.map((v,i)=>Math.max(-5,Math.min(5,(v-mu[i])/sd[i])))]}
  const model={},counts={},X=train.map(z=>std(z.x))
  for(const name of ['single','joint'])for(const side of [1,-1]){
    const key=name+(side===1?'Up':'Down')
    const y=train.map(z=>+(z[name]===side)),w=Array(9).fill(0)
    counts[key]=sum(y)
    const prob=x=>{
      let value=0
      for(let j=0;j<9;j++)value+=w[j]*x[j]
      return 1/(1+Math.exp(-value))
    }
    let k=0
    for(;k<5000;k++){
      const grad=w.map((v,j)=>j?v/10:0)
      for(let i=0;i<N;i++){
        const v=(prob(X[i])-y[i])/N
        for(let j=0;j<9;j++)grad[j]+=v*X[i][j]
      }
      if(Math.max(...grad.map(Math.abs))<1e-12)break
      for(let j=0;j<9;j++)w[j]-=.65*grad[j]
    }
    must(k<5000)
    model[key]=prob
  }
  const grid=get('pd09-ny/results/ledger.csv')
  const events=get('pd08-timing/results/market.csv').filter(r=>r.policy==='NY')
  const matches=new Map(events.filter(e=>e.matched>=0).map(e=>[e.venue+e.start+':'+e.matched,e.side]))
  const prices=new Map()
  for(const m of get('pd10-expansion/prices/bars.csv.gz')){
    must(!prices.has(m.venue+m.t))
    prices.set(m.venue+m.t,m)
  }
  const handoff=JSON.parse(read('pd11-direct/audit.json'))
  const source=get('pd10-expansion/prices/sources.csv')
  must(source.length===247&&source.every(x=>x.status==='ok'&&/^[0-9a-f]{64}$/.test(x.sha256)))
  const rows=get('pd12-persistence/ledger.csv'),calls=get('pd12-persistence/frozen.csv')
  const points=get('pd12-persistence/summary.csv'),ci=get('pd12-persistence/intervals.csv')
  const previous=get('pd10-expansion/results/ledger.csv')
  must(rows.length===247&&prices.size===14820&&N===1349)
  must(Math.max(...train.map(x=>x.t))+12*F<Math.min(...rows.map(x=>x.t)))
  let error=0
  for(const [j,r] of rows.entries()){
    const base=grid.find(x=>x.decision_ms===r.t&&x.venue===r.venue)
    for(const key of Object.keys(calls[j]))must(r[key]===calls[j][key])
    const features=std(labels.map(k=>base[k]))
    for(const [k,f] of Object.entries(model))error=Math.max(error,Math.abs(r[k]-f(features)))
    must(r.single===Math.sign(r.singleUp-r.singleDown)&&r.joint===Math.sign(r.jointUp-r.jointDown))
    const a=r.jointUp*(1-r.jointDown)*counts.jointDown*(N-counts.jointUp)
    const b=r.jointDown*(1-r.jointUp)*counts.jointUp*(N-counts.jointDown)
    must(r.adjusted===Math.sign(a-b))
    must(r.first===base.minute&&r.market===(matches.get(r.venue+base.start+':'+base.i)||0))
    const q=Array.from({length:60},(_,i)=>prices.get(r.venue+(r.t+i*60000)))
    const origin=previous.find(x=>x.t===r.t&&x.venue===r.venue)
    for(const lag of [1,2,5,10]){
      const y=checkPath(q.slice(lag),q[lag].o,600000,60000)
      must(y===r['later'+lag]&&(y===base.minute?y:0)===r['target'+lag])
      const m=(q.at(-1).c-q[lag].o)/q[lag].o
      close(m,r['move'+lag])
      close(r.wick*m*10000.001-7*(2+m),origin['net'+lag])
    }
    for(const sec of [0,15,89,90])must(r['recv'+sec]===(origin['y'+sec]===r.later5?r.later5:0))
  }
  must(error<1e-8,error)
  const num=(r,f)=>r.filter(f).length
  for(const h of handoff.paths){
    const d=rows.filter(x=>(!h.side||x.wick===h.side)&&(!h.gated||x.pd11))
    must(d.length===h.n&&num(d,x=>x.wick===x['target'+h.lag])===h.kept&&num(d,x=>x.wick===x['later'+h.lag])===h.hit)
  }
  for(const s of points){
    const match=x=>s.group==='all'||x.venue+(x.year||1+Number(x.start.slice(0,4)))===s.group
    const side=v=>s.side?v===s.side:v!==0
    const g=rows.filter(match), d=g.filter(x=>side(x[s.rule]))
    const good=k=>num(d,x=>x[s.rule]===x[k])
    must(d.length===s.n&&s.right===good('target5')&&s.miss+s.right===num(g,x=>side(x.target5)))
    must(s.nyMiss+good('first')===num(grid,x=>match(x)&&side(x.minute)))
    must(s.marketMiss+good('market')===num(events,x=>match(x)&&side(x.side)))
    if(d.length)for(const lag of [1,2,5,10]){
      for(const [cost,k,u] of [['net',7,.001],['stress',15,.005]]){
        const returns=d.map(x=>x[s.rule]*x['move'+lag]*(10000+u)-k*(2+x['move'+lag]))
        close(sum(returns)/returns.length,s[cost+lag])
      }
    }
  }
  let seed=1212n
  const blocks=Array.from({length:78},()=>[])
  for(const r of rows)blocks[(r.year-2025)*39+Math.floor((Math.floor(r.t/day)-Date.UTC(r.year,2,21)/day)/7)].push(r)
  const diffs=[[],[]]
  for(let j=0;j<10000;j++){
    let n=0,main=0,base=0,one=0
    for(const k of [0,39])for(let i=0;i<39;i++){
      seed=(1664525n*seed+1013904223n)%4294967296n
      for(const x of blocks[k+Number(39n*seed/4294967296n)]){
        n++;main+=+(x.joint===x.target5);base+=+(x.wick===x.target5);one+=+(x.single===x.target5)
      }
    }
    diffs[0].push((main-base)/n)
    diffs[1].push((main-one)/n)
  }
  for(const [i,a] of diffs.entries()){
    a.sort((u,v)=>u-v)
    close(a[124]*.0125+a[125]*.9875,ci[i].low)
    close(a[9874]*.9875+a[9875]*.0125,ci[i].high)
  }
  const unique=d=>new Set(d.map(x=>x.t)).size
  const overlap=rows.filter(x=>x.target5!==0)
  return {status:'PASS',N,counts,maxScoreError:Number(error.toPrecision(3)),calls:rows.length,
    timestamps:unique(rows),jointEligible:overlap.length,eligibleTimes:unique(overlap),summaryRows:points.length,
    refit:'gradient descent',minutes:prices.size,priorGroups:handoff.paths.length,pairedReplicates:10000,
    firstAnchor:'PD-09 published minute labels',secondAnchor:'recomputed from archived minute bars'}
}
module.exports={audit}
if(require.main===module)console.log(JSON.stringify(audit(require('./fit.cjs').disk),null,2))
