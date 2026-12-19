import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {gunzipSync} from 'node:zlib'
import test from 'node:test'
import {readLegacy} from './public/legacy.mjs'

const F = 300000, midnight = Date.UTC(2026,11,19)
const file = name => readFileSync(new URL(name,import.meta.url))
const gz = name => JSON.parse(gunzipSync(file(name+'.json.gz')))
const raw = {}
for (const key of ['swap','idx','mark'])
  raw[key] = [0,950,1900].flatMap(i=>gz('../v15-17-plus/inputs/'+key+'-'+i))
for (const key of ['quarter','hour','spot','day','four'])
  raw[key] = gz('../v16-gates/inputs/'+key)

// Extend the left edge of the archived 540-bar window with actual 4h OHLCV
// from the board tape so the earlier V16 opening can be replayed as of its date.
const tape = JSON.parse(file('public/tape.json'))
for (let i=(raw.four[0][0]-tape.start)/F-48; i>=0; i-=48) {
  const rows = tape.bars.slice(i,i+48), start = tape.start+i*F
  raw.four.unshift([start,rows[0][0],Math.max(...rows.map(b=>b[1])),Math.min(...rows.map(b=>b[2])),
    rows.at(-1)[3],rows.reduce((s,b)=>s+b[4],0),start+48*F-1,null,null,null,null])
}
const swap = t => raw.swap.find(b=>b[0]===t)
const recent = file('../v16-gates/results/recent.csv').toString().trim().split('\n')
  .slice(1).map(x=>x.split(','))

function replay(t) {
  let now
  t.mock.method(Date,'now',()=>now)
  return (cut,change=()=>{}) => {
    now = cut+20000
    return readLegacy(async (url,opts)=>{
      const {hostname,pathname,searchParams:p} = new URL(url)
      assert.ok(['fapi.binance.com','data-api.binance.vision'].includes(hostname))
      assert.equal(opts.credentials,'omit')
      assert.equal(opts.redirect,'error')
      let key, data
      if (pathname.endsWith('/time')) {
        key = 'time'
        data = {serverTime:now}
      } else if (pathname.endsWith('/ticker/price')) {
        key = 'tick'
        data = {symbol:'BTCUSDT',price:swap(cut-F)[4],time:now}
      } else {
        key = hostname==='data-api.binance.vision' ? 'spot' : pathname.includes('indexPrice') ? 'idx' :
          pathname.includes('markPrice') ? 'mark' :
          ({'5m':'swap','15m':'quarter','1h':'hour','4h':'four','1d':'day'})[p.get('interval')]
        assert.equal(p.get(key==='idx'?'pair':'symbol'),'BTCUSDT')
        assert.ok(+p.get('endTime')<cut)
        const subset = raw[key].filter(b=>b[0]>=+p.get('startTime') && b[6]<=+p.get('endTime'))
        assert.equal(subset.length,+p.get('limit'))
        data = structuredClone(subset)
      }
      change(key,data,()=>{ now=cut+F })
      return {ok:true,json:async()=>data}
    })
  }
}

test('V15 and V17.1 archived calls use separate decisions, opens, and a common expiry',async t=>{
  const load = replay(t)
  const calls = file('../v15-17-plus/calls.csv').toString()
  assert.match(calls,/12-19 07:55,V15,1,/)
  assert.match(calls,/12-19 08:00,V17.1,1,/)
  for (let i=-1;i<=12;i++) {
    const cut = midnight+i*F
    const result = await load(cut)
    assert.deepEqual(JSON.parse(JSON.stringify(result)),result)
    const [a,b,c] = result.models
    assert.deepEqual([a.version,b.version,c.version],['V15','V16','V17'])
    assert.deepEqual([a.t,b.t,c.t],[cut,cut-cut%(3*F),cut])
    assert.deepEqual([a.side,b.side,c.side],[+(i<5),0,+(i>=0 && i<5)])
    for (const [m,origin] of [[a,midnight-F],[c,midnight]]) {
      const due = midnight+5*F
      if (cut<origin || cut>=due) {
        assert.equal(m.signalTime,null)
        assert.equal(m.entry,null)
      }
      if (cut<origin) continue
      const event = cut<due ? m : m.last
      assert.equal(event.side,1)
      assert.equal(event.signalTime,origin)
      assert.equal(event.signalPrice,+swap(origin-F)[4])
      assert.equal(event.entryTime,origin+F)
      assert.equal(event.entry,cut>=origin+2*F ? +swap(origin+F)[1] : null)
      assert.equal(event.due,due)
      if (cut>=due) {
        assert.equal(event.exitTime,due)
        assert.equal(event.exit,+swap(due-F)[4])
      }
    }
  }
})

test('loss on a completed close removes both signals without filling at that instant',async t=>{
  const load = replay(t)
  for (const n of [1,2]) {
    const cut = midnight+n*F
    const {models:[a,,c]} = await load(cut,(key,bars)=>{
      if (key==='swap' && bars.length===260) {
        bars.at(-1)[3] = '45490'
        bars.at(-1)[4] = '45500'
      }
    })
    assert.deepEqual([a.side,c.side],[0,0])
    assert.deepEqual([a.why,c.why],['已触及失效线','已经失效'])
    assert.deepEqual([a.last.exitTime,a.last.exit],[cut,45500])
    if (n===1) assert.notEqual(c.last?.signalTime,midnight)
    else assert.deepEqual([c.last.signalTime,c.last.exitTime,c.last.exit],[midnight,cut,45500])
  }
})

test('V16 reproduces the archived short, trailing state and loss of trend',async t=>{
  const load = replay(t)
  const signal = Date.UTC(2026,11,16,6), exit = Date.UTC(2026,11,17,8)
  for (const cut of [signal-3*F,signal,signal+2*F,signal+12*F,exit-3*F,exit]) {
    const {models:[,m]} = await load(cut)
    const [,time,side,,phase,why] = recent.find(r=>+r[1]===cut-cut%(3*F))
    assert.deepEqual([m.t,m.side,m.why],[+time,+side,phase||why])
    if (m.side) {
      assert.equal(m.signalTime,signal)
      assert.equal(m.entryTime,signal+F)
      assert.equal(m.entry,cut>=signal+2*F ? +swap(signal+F)[1] : null)
      assert.ok(m.stop>0 && m.due>cut)
    }
    if (cut===exit) {
      assert.equal(m.signalTime,null)
      assert.equal(m.last.signalTime,signal)
      assert.equal(m.last.exitTime,exit)
      assert.equal(m.last.exit,+swap(exit-F)[4])
    }
  }
})

test('failed independent inputs suspend only dependent versions',async t=>{
  const load = replay(t)
  for (const [key,damage,expected] of [
    ['spot',x=>x.pop(),[1,null,1]],
    ['mark',x=>x.pop(),[null,0,null]],
    ['swap',x=>{if(x.length===260)x.at(-1)[9]=null},[1,0,null]]
  ]) {
    const result = await load(midnight+2*F,(name,x)=>{ if(name===key) damage(x) })
    assert.deepEqual(result.models.map(m=>m.side),expected)
    for (const m of result.models.filter(m=>m.side===null))
      assert.deepEqual([m.entry,m.signalTime,m.last],[null,null,null])
  }
})

test('reject mismatched closes, stale quotes, clock drift and crossed cutoffs',async t=>{
  const load = replay(t)
  for (const [key,change,reason] of [
    ['quarter',x=>x.at(-1)[4]=+x.at(-1)[4]+0.1,/不同周期/],
    ['tick',x=>x.time-=12000,/过期/],
    ['tick',x=>x.price*=1.1,/相差过大/],
    ['time',x=>x.serverTime-=35000,/偏差/],
    ['tick',(x,advance)=>{advance(); x.time=Date.now()},/跨越收盘/]
  ]) await assert.rejects(load(midnight+3*F,(name,x,next)=>{if(name===key)change(x,next)}),reason)
})
