const {test}=require('node:test')
const assert=require('node:assert/strict')
const {model,stages,feed}=require('./archive.cjs')
const {recent,week,replay}=require('./replay.cjs')
const {data,raw}=recent()
const rows=week()
const Q=900000,H=4*Q,D=24*H

test('same observations after removing all later candles',()=>{
  const widths={quarter:Q,hour:H,spot:H,four:4*H,day:D}
  const indices=new Set([0,1,99,402,403,404,506,507,670,671])
  for(let i=0;i<rows.length;i+=31) indices.add(i)
  for(const i of indices) {
    const cut=rows[i].t
    const trimmed={start:data.start,cut}
    for(const [k,step] of Object.entries(widths))
      trimmed[k]=data[k].filter(b=>b.t+step<=cut)
    assert.deepEqual(replay(trimmed,cut)[0],rows[i])
  }
})
test('real tab loader, time checks, trigger retreat and unchanged original',async()=>{
  const mock=async url=>{
    const u=new URL(url),p=u.searchParams
    const k=u.hostname==='data-api.binance.vision'?'spot':
      ({'15m':'quarter','1h':'hour','4h':'four','1d':'day'})[p.get('interval')]
    const candles=raw[k].filter(b=>b[0]>=+p.get('startTime')&&b[6]<=+p.get('endTime'))
    assert.equal(candles.length,+p.get('limit'))
    return {ok:true,json:async()=>candles}
  }
  const load=new Function('V16','V16Stages','M','H','D','fetch','must','parseTime','positive',
    feed+';return trendFeed.load')(model,stages,60000,H,D,mock,assert,Number,Number)
  // Archived HTTP responses include exactly 540 four-hour candles for the last cut.
  for(const i of [670,671]) {
    const actual=await load(rows[i].t)
    assert.deepEqual(actual.observation,rows[i])
  }
  assert.deepEqual(rows.slice(-2).map(x=>[x.level,x.side,x.official]),[[2,1,0],[1,1,0]])
  assert.equal(rows.at(-1).barrier,46380)
  assert.equal(rows.at(-1).adx.toFixed(1),'18.3')
  assert.equal(rows.at(-1).day,-1)
  assert.equal(rows[403].official,-1)
  assert(rows[507].ended)
})
test('missing inputs, zeros, conflicting volume, boundaries and ongoing tracking',()=>{
  const r=model.run(data).last,bars=data.quarter.slice(-9)
  const read=(x,q=bars)=>stages.read(x,q,model.trigger)
  assert.equal(read(null),null)
  assert.equal(read(r,bars.slice(1)),null)
  assert.equal(read({...r,t:r.t+Q}),null)
  assert.equal(read({...r,h:{...r.h,t:r.h.t-H}}),null)
  assert.equal(read({...r,h:{...r.h,spot:NaN}}),null)
  for(const h of [{spot:0},{perp:0},{c:r.h.ema},{perp:-1},{spot:-1}])
    assert.equal(read({...r,h:{...r.h,...h}}).level,0)
  const held=read({...r,live:{s:-1,t:r.t-H,phase:'衰减'}})
  assert.deepEqual([held.level,held.side,held.official],[3,-1,-1])
  const previous=bars.slice(0,-1)
  const current={...bars.at(-1),h:46381,c:46380}
  assert.equal(read({...r,c:46380},[...previous,current]).level,1)
  assert.equal(read({...r,c:46381},[...previous,{...current,c:46381}]).level,2)
  assert.equal(read(r,[...previous,{...bars.at(-1),l:r.h.ema}]).fired,'回踩小时均线后收回')
})
