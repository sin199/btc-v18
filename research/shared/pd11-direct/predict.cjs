'use strict'
// Run with Node >= 20 in this directory. Data loader is replaceable for an in-memory replay.
function disk(path) {
  const buf = require('node:fs').readFileSync('../'+path)
  return (path.endsWith('.gz')?require('node:zlib').gunzipSync(buf):buf).toString('utf8')
}
function csv(rows) {
  const keys=Object.keys(rows[0])
  return [keys.join(','),...rows.map(r=>keys.map(k=>r[k]??'').join(','))].join('\n')+'\n'
}
function parse(text) {
  const [head,...lines]=text.trim().split(/\r?\n/), keys=head.split(',')
  return lines.map(line=>{
    const values=line.split(',')
    if(values.length!==keys.length) throw Error('width')
    return Object.fromEntries(keys.map((k,i)=>[k,values[i]!==''&&isFinite(values[i])?+values[i]:values[i]]))
  })
}
const ok=(x,msg='invariant')=>{if(!x)throw Error(msg)}
const sum=x=>x.reduce((a,b)=>a+b,0), avg=x=>x.length?sum(x)/x.length:null
const sides=[1,-1], F=300000
const features=['rv','weekend','compression','flow','depth']
const dot=(a,b)=>sum(a.map((v,i)=>v*b[i]))
const logistic=x=>1/(1+Math.exp(-x))
function feature(b,t) {
  ok(b.length===16 && b.every((p,i)=>p.t===t+(i-16)*F && p.v>0))
  const old=b.slice(1,-3), recent=b.slice(-3), c=b.at(-1).c
  const high=a=>Math.max(...a.map(p=>p.h)), low=a=>Math.min(...a.map(p=>p.l))
  const u=high(old),l=low(old)
  const wick=+(low(recent)<l && c>l)- +(high(recent)>u && c<u)
  const q=b.slice(1).map((z,i)=>Math.log(z.c/b[i].c)**2)
  return {wick,rv:Math.log(Math.max(1e-10,Math.sqrt(sum(q.slice(-12))))),
    weekend:+(new Date(t).getUTCDay()%6===0),
    compression:.5*Math.log(Math.max(1e-20,avg(q.slice(-3)))/Math.max(1e-20,avg(q.slice(0,-3)))),
    flow:Math.log(avg(recent.map(x=>x.v))/avg(old.map(x=>x.v))),
    depth:wick*(c-(wick===1?l:u))/Math.max(u-l,1e-10),trend:Math.sign(c-b[3].c)}
}
function winter(read) {
  const z=parse(read('pd09-ny/winter/bars.csv.gz')), list=[]
  ok(z.length===555*37)
  for(let j=0;j<z.length;j+=37){
    const t=z[j+24].t+F, year=new Date(t).getUTCFullYear()
    if(year<2025) continue
    list.push({t,start:String(year-1)+'-12-16',venue:'winter',...feature(z.slice(j+9,j+25),t)})
  }
  ok(list.length===158)
  return list
}

// Cholesky solve for the positive definite logistic Hessian.
function solve(H,g){
  const l=H.map(row=>row.map(()=>0))
  for(let i=0;i<g.length;i++)for(let j=0;j<=i;j++){
    const v=H[i][j]-dot(l[i],l[j])
    l[i][j]=i===j?Math.sqrt(v):v/l[j][j]
  }
  const x=g.map(()=>0)
  for(let i=0;i<x.length;i++)x[i]=(g[i]-dot(l[i],x))/l[i][i]
  for(let i=x.length-1;i>=0;i--)x[i]=(x[i]-dot(l.map(row=>row[i]).slice(i+1),x.slice(i+1)))/l[i][i]
  return x
}
function fit(rows){
  const mu=features.map(f=>avg(rows.map(r=>r[f])))
  const sd=features.map((f,i)=>Math.sqrt(avg(rows.map(r=>(r[f]-mu[i])**2))))
  const design=r=>[1,...features.map((f,i)=>Math.max(-5,Math.min(5,(r[f]-mu[i])/sd[i])))]
  const X=rows.map(design)
  let w=X[0].map(()=>0)
  for(let k=0;k<50;k++){
    const p=X.map(a=>logistic(dot(a,w)))
    const g=w.map((v,i)=>avg(X.map((a,j)=>a[i]*(p[j]-rows[j].y)))+(i ? .1*v:0))
    if(Math.max(...g.map(Math.abs))<1e-12) break
    const H=w.map((v,i)=>w.map((_,m)=>avg(X.map((a,j)=>a[i]*a[m]*p[j]*(1-p[j])))+(i&&i===m ? .1:0)))
    const step=solve(H,g)
    w=w.map((v,i)=>v-step[i])
    ok(k<49)
  }
  const score=r=>logistic(dot(design(r),w))
  const cut=rows.map(score).sort((a,b)=>a-b)[Math.floor(rows.length*.2)]
  return {score,cut}
}
function predict(read=disk){
  const prior=parse(read('pd08-timing/history-js/primary.csv')).filter(r=>r.common===1&&r.hour===9)
  const lookup=new Map(prior.map(r=>[r.decision,r.y15]))
  const train=parse(read('pd10-expansion/frozen/history.csv')).map(r=>{
    ok(lookup.has(r.t))
    return {...r,y:+(r.wick===lookup.get(r.t))}
  })
  const recent=parse(read('pd10-expansion/frozen/calls.csv'))
  const test=recent.concat(winter(read).filter(x=>x.wick))
  ok(lookup.size===1349 && train.length===345 && recent.length===247)
  ok(Math.max(...lookup.keys())+12*F<Math.min(...test.map(r=>r.t)))
  const fitters=new Map(sides.map(s=>[s,fit(train.filter(r=>r.wick===s))]))
  return csv(test.map(r=>{
    const {score,cut}=fitters.get(r.wick), p=score(r)
    return {venue:r.venue,t:r.t,wick:r.wick,p:p.toFixed(10),cut:cut.toFixed(10),send:+(p>=cut)}
  }))
}
if(typeof module!=='undefined'){
  module.exports={predict,disk,winter,parse,csv,ok,sum,avg,sides,F}
  if(require.main===module) process.stdout.write(predict())
}
