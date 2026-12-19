const test=require('node:test'),assert=require('node:assert/strict')
const {create}=require('./engine.cjs')
const {inputs}=require('./replay.cjs')
const {events,outcome,append,summarize,F}=require('./metrics.js')
const t=1797642000000
test('settlement uses delayed basis and requires a complete horizon',()=>{
  const p=new Map([[t,80],[t+F,100],[t+7*F,90],[t+10*F,100]])
  assert.equal(outcome(p,t+6*F,t,30,1).status,'待到期')
  assert.equal(outcome(p,t+7*F,t,30,1).win,false)
  assert.equal(outcome(p,t+7*F,t,30,-1).win,true)
  assert.equal(outcome(p,t+10*F,t,45,-1).win,false)
  assert.equal(outcome(p,t+13*F,t,60,-1).status,'缺价')
  assert.equal(outcome(p,t+13*F,t,60,0).status,'观望')
})
test('repeated sides do not count as new forecasts, including V16 stage changes',()=>{
  const row=(i,a,b)=>({t:t+i*F,a:[0,a,0],b:[0,b,0]})
  const list=events([row(0,0,1),row(1,0,1),row(2,1,1),row(3,1,-1),row(4,0,0)])
  assert.deepEqual(list.map(r=>[r.a,r.b]),[[0,1],[1,0],[0,-1]])
  const s=summarize(list,new Map(),t+7*F,30)
  assert.equal(s[1].b.calls,2)
  assert.equal(s[1].b.missing,1)
  assert.equal(s[1].b.pending,1)
  assert.equal(s[1].a.calls,1)
  assert.equal(summarize(list,new Map(),t+7*F,30,1)[1].b.calls,1)
})
test('book deduplicates snapshots without retroactively inserting calls',()=>{
  const item={row:{t,c:4,a:[0,0,0],b:[0,1,0]},at:t+123,bars:[[t-F,3],[t,4]]}
  const saved=append({rows:[],prices:[]},item)
  assert.deepEqual(saved,append(saved,item))
  assert.equal(saved.rows.length,1)
  assert.throws(()=>append(saved,{...item,at:t+F}))
  assert.throws(()=>append(saved,{...item,bars:[[t,3]]}))
  assert.throws(()=>append(saved,{...item,row:{...item.row,b:[0,-1,0]}}))
})
test('public loaders reproduce archived screenshot and reject broken alignment',async()=>{
  const {raw}=inputs()
  const read=async url=>{
    const u=new URL(url),p=u.searchParams
    const k=u.hostname==='data-api.binance.vision'?'spot':u.pathname.includes('indexPrice')?'idx':
      u.pathname.includes('markPrice')?'mark':({'5m':'swap','15m':'quarter','1h':'hour','4h':'four','1d':'day'})[p.get('interval')]
    const a=raw[k].filter(r=>r[0]>=+p.get('startTime')&&r[6]<=+p.get('endTime'))
    assert.equal(a.length,+p.get('limit'))
    return {json:async()=>a,ok:true}
  }
  const e=create(read)
  const v=(await e.trendFeed.load(t)).observation
  const d=await e.feedBars(t)
  const frame=e.compute(d,v)
  assert.deepEqual(frame.a,[0,0,0])
  assert.deepEqual(frame.b,[0,1,0])
  assert.throws(()=>e.compute(d,{...v,t:t-3*F}))
  assert.throws(()=>e.compute(d,{...v,c:v.c+10}))
  d.xs.at(-1).ofi=null
  assert.throws(()=>e.compute(d,v))
})
