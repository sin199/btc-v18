'use strict'
// PD-12. Only the historical archive contributes labels, normalization or coefficients.
function disk(file){
  const b=require('node:fs').readFileSync('../'+file)
  return (file.endsWith('.gz')?require('node:zlib').gunzipSync(b):b).toString('utf8')
}
function ok(test,why='constraint'){ if(!test)throw Error(why) }
function parse(text){
  const [header,...rows]=text.trim().split(/\r?\n/), cols=header.split(',')
  return rows.map(line=>{
    const values=line.split(',')
    ok(values.length===cols.length,'CSV width')
    return Object.fromEntries(cols.map((k,j)=>[k,values[j]!==''&&isFinite(values[j])?Number(values[j]):values[j]]))
  })
}
function csv(rows){
  const cols=Object.keys(rows[0])
  return [cols.join(','),...rows.map(r=>cols.map(k=>r[k]??'').join(','))].join('\n')+'\n'
}
const F=300000, sum=x=>x.reduce((a,b)=>a+b,0), mean=x=>x.length?sum(x)/x.length:null
const fields='ret60 ret15 position range volume weekend above_back below_back'.split(' ')
function inputs(a,t){
  ok(a.length===16&&a.every((z,i)=>z.v>0&&z.t===t+(i-16)*F))
  const p=a[15].c
  const hi=b=>Math.max(...b.map(z=>z.h)), lo=b=>Math.min(...b.map(z=>z.l))
  const u=hi(a.slice(-12)), d=lo(a.slice(-12))
  const old=a.slice(1,13), now=a.slice(-3)
  const ret=a.slice(-12).map((z,i)=>Math.log(z.c)-Math.log(a[i+3].c))
  const scale=Math.hypot(...ret)||1
  return [sum(ret)/scale,sum(ret.slice(-3))/scale,u>d?(p-d)/(u-d):0,(u-d)/p,
    mean(now.map(x=>x.v))/mean(old.map(x=>x.v)),+(new Date(t).getUTCDay()%6===0),
    +(hi(now)>hi(old)&&hi(old)>p),+(lo(now)<lo(old)&&lo(old)<p)]
}
// Candle open gives the lower bound. Expansions use only completed 5m closes.
function direction(a,p,start){
  const x=a.find(z=>z.h/p-1>=.0025-1e-12||1-z.l/p>=.0025-1e-12)
  if(!x||x.t<start+600000)return 0
  const sign=+(x.h/p-1>=.0025-1e-12)- +(1-x.l/p>=.0025-1e-12)
  const end=a.at(-1).t-a[0].t
  const step=end/(a.length-1)
  const y=a.find(z=>(z.t+step)%F===0&&Math.abs(z.c/p-1)>=.005-1e-12)
  return y&&Math.sign(y.c-p)===sign?sign:0
}
function solve(a,g){
  const t=a.map((r,j)=>r.concat(g[j]))
  for(let j=0;j<g.length;j++){
    const pivot=t[j][j]
    ok(pivot>1e-12)
    t[j]=t[j].map(x=>x/pivot)
    for(let i=0;i<g.length;i++)if(i!==j){
      const v=t[i][j]
      t[i]=t[i].map((x,k)=>x-v*t[j][k])
    }
  }
  return t.map(r=>r.at(-1))
}
const score=(w,x)=>1/(1+Math.exp(-sum(x.map((v,i)=>v*w[i]))))
function train(X,y){
  let w=X[0].map(()=>0)
  for(let step=0;step<40;step++){
    const p=X.map(x=>score(w,x))
    const g=w.map((v,j)=>mean(X.map((x,i)=>x[j]*(p[i]-y[i])))+(j ? .1*v:0))
    if(Math.max(...g.map(Math.abs))<1e-11)return w
    const h=w.map((v,j)=>w.map((_,k)=>mean(X.map((x,i)=>x[j]*x[k]*p[i]*(1-p[i])))+(j===k&&j>0 ? .1:0)))
    const delta=solve(h,g)
    w=w.map((v,j)=>v-delta[j])
  }
  throw Error('non-convergence')
}
function fit(read=disk){
  const A=new Map(parse(read('pd08-timing/archive/ny.csv.gz')).map(r=>[r.t,r]))
  const days=parse(read('pd08-timing/history-js/primary.csv')).filter(r=>r.hour===9&&r.common===1)
  const history=days.map(r=>{
    const t=r.decision
    const past=Array.from({length:16},(_,i)=>A.get(t+(i-16)*F))
    const path=Array.from({length:12},(_,i)=>A.get(t+i*F))
    ok(path.every(z=>z.v>0))
    const single=direction(path,past.at(-1).c,t+15000)
    ok(single===r.y15,'historical label')
    const later=direction(path.slice(1),path[1].o,t+F)
    return {x:inputs(past,t),single,joint:single===later?single:0}
  })
  const test=parse(read('pd09-ny/frozen/calls.csv')).filter(z=>Math.abs(z.wick)===1)
  ok(history.length===1349&&test.length===247&&Math.max(...days.map(r=>r.decision))+12*F<Math.min(...test.map(r=>r.decision_ms)))
  const mu=fields.map((f,i)=>mean(history.map(r=>r.x[i])))
  const sd=mu.map((m,i)=>Math.sqrt(mean(history.map(r=>(r.x[i]-m)**2))))
  const design=x=>[1,...x.map((v,j)=>Math.max(-5,Math.min(5,(v-mu[j])/sd[j])))]
  const X=history.map(z=>design(z.x))
  const models={}
  for(const name of ['single','joint'])for(const side of [1,-1]){
    const y=history.map(z=>+(z[name]===side))
    models[name+(side>0?'Up':'Down')]={n:sum(y),weights:train(X,y)}
  }
  const calls=test.map(r=>{
    const x=design(fields.map(f=>r[f]))
    ok(x.every(Number.isFinite)&&r.ready==='True')
    const out={venue:r.venue,t:r.decision_ms,wick:r.wick,trend:r.trend}
    for(const k of ['single','joint']){
      const up=score(models[k+'Up'].weights,x), down=score(models[k+'Down'].weights,x)
      out[k+'Up']=up.toFixed(10)
      out[k+'Down']=down.toFixed(10)
      out[k]=Math.sign(up-down)||r.wick
    }
    return out
  })
  return {calls,models,mu,sd}
}
module.exports={fit,disk,ok,parse,csv,direction,F,mean,sum}
if(require.main===module)process.stdout.write(csv(fit().calls))
