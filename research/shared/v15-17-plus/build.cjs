const fs=require('node:fs'),path=require('node:path')
const {local,code}=require('./engine.cjs')
const {backtest}=require('./replay.cjs')
const {events,summarize,stamp,outcome}=require('./metrics.js')
const encode=x=>JSON.stringify(x).replaceAll('<','\\u003c')
const ids=['V15','V16','V17.1']
function tables({rows:[warm,...rows],prices},out){
  const list=events(rows,warm),map=new Map(prices),end=rows.at(-1).t
  let report='model,mode,minutes,side,calls,scored,correct,pending,missing,accuracy\n'
  for(const minutes of [30,45,60])for(const side of [0,1,-1]){
    const scores=summarize(list,map,end,minutes,side)
    for(const [j,m] of scores.entries())for(const k of ['a','b']){
      const v=m[k]
      report+=[ids[j],k,minutes,side,v.calls,v.n,v.hit,v.pending,v.missing,v.n?(v.hit/v.n).toFixed(6):''].join(',')+'\n'
    }
  }
  let extra='model,minutes,calls,scored,correct,pending,missing,accuracy\n'
  for(const minutes of [30,45,60]){
    const scores=summarize(list.filter(e=>e.b&&!e.row.a[e.j]),map,end,minutes)
    scores.forEach(({b},j)=>{extra+=[ids[j],minutes,b.calls,b.n,b.hit,b.pending,b.missing,b.n?(b.hit/b.n).toFixed(6):''].join(',')+'\n'})
  }
  fs.writeFileSync(path.join(out,'extra.csv'),extra)
  let calls='beijing,model,a,b,price5,price35,price50,price65,a30,a45,a60,b30,b45,b60\n'
  for(const {j,t,a,b} of list)calls+=[stamp(t),ids[j],a,b,...[5,35,50,65].map(i=>map.get(t+i*60000)),
    ...[a,b].flatMap(s=>[30,45,60].map(m=>s?outcome(map,end,t,m,s).status:''))].join(',')+'\n'
  fs.writeFileSync(path.join(out,'scores.csv'),report)
  fs.writeFileSync(path.join(out,'calls.csv'),calls)
}
function build(source,out){
  fs.mkdirSync(out,{recursive:true})
  tables(source,out)
  const {rows,prices}=source
  const dict=[...new Set(rows.flatMap(r=>[...r.orig,...r.plus]))]
  const keys=Object.keys(rows[0])
  const data={dict,keys,frames:rows.map(r=>keys.map(k=>['orig','plus'].includes(k)?r[k].map(d=>dict.indexOf(d)):r[k])),prices}
  const page=local('index.tpl').replace('/*STYLE*/',()=>local('style.css')).replace('/*LOGIC*/',()=>
    [code,local('metrics.js'),'const bundle='+encode(data)+';',local('view.js')].join('\n'))
  fs.writeFileSync(path.join(out,'BTC-Plus.html'),page)
}
module.exports={build,tables}
if(require.main===module)backtest().then(book=>build(book,process.argv[2]||__dirname))
