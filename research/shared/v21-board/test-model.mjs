import assert from 'node:assert/strict'
import test from 'node:test'
import {evaluate} from './public/model.mjs'

const BAR = 14_400_000, SLOT = 2*BAR, T = 1000*BAR

function tape(sign = 1, onset = 950) {
  const bars = Array.from({length:1000}, (_,i) => {
    const close = 2000 + sign*Math.max(0, i-onset+1)
    return [i*BAR,close,close+1,close-1,close,100]
  })
  const rates = Array.from({length:200}, (_,i) => [(300+i)*SLOT,-sign*(300+i)*1e-7])
  return {bars,rates}
}

function feed(sign, onset) {
  return {bn:tape(sign,onset),by:tape(sign,onset),asOf:T}
}

test('open repeats share a count across midnight, in both directions', () => {
  for (const sign of [-1,1]) {
    const rows = evaluate(feed(sign))
    assert.equal(rows.length,60)
    let open = 0, midnight = 0
    for (const [j,r] of rows.entries()) {
      assert.equal(r.t,T-(59-j)*SLOT)
      assert.equal(r.fund,sign)
      assert.equal(r.chosen,r.trend === sign)
      const main = r.t%(3*SLOT) !== 0
      assert.equal(r.window,main ? 'open' : 'midnight')
      assert.equal(r.prior,main ? open : midnight)
      assert.equal(r.signal,r.chosen && main && open > 0 ? sign : 0)
      if (r.chosen) main ? open++ : midnight++
    }
    assert.ok(open > 2 && midnight > 2)
    assert.equal(rows.at(-1).signal,sign)
  }
})

test('flat seed, two rising bars, and 3 vs 90 previous settlements', () => {
  const {bn, trend} = evaluate(feed(1,998)).at(-1)
  assert.equal(trend,0)
  const near = (a,b) => assert.ok(Math.abs(a-b) < 1e-10)
  for (const n of [20,50,200]) {
    const alpha = 2/(n+1)
    near(bn['ema'+n],2000+alpha+(2-alpha)*alpha)
  }
  near(bn.adx,100*27/196)
  near(bn.plus,50*27/196)
  assert.equal(bn.minus,0)
  near(bn.gap,-0.0465)
})

test('trend and funding are independent, including one-sided disagreement', () => {
  const x = feed()
  x.by.rates = tape(-1).rates
  const a = evaluate(x).at(-1)
  assert.deepEqual([a.trend,a.fund,a.chosen,a.signal],[1,0,false,0])
  x.by = tape(-1)
  x.by.rates = x.bn.rates
  const b = evaluate(x).at(-1)
  assert.deepEqual([b.trend,b.fund,b.chosen,b.signal],[0,1,false,0])
  x.bn.rates = x.by.rates = x.bn.rates.map(([t]) => [t,1e-4])
  x.bn.rates.at(-1)[1] += 1e-15
  assert.equal(evaluate(x).at(-1).fund,0)
})

test('T funding, an unfinished candle and the following 4h close cannot change T', () => {
  const x = feed()
  const expected = evaluate(x)
  for (const v of [x.bn,x.by]) {
    v.rates.push([T,.25])
    v.bars.push([T,100,200,10,50,500])
  }
  for (const asOf of [T,T+BAR-1,T+BAR]) {
    assert.deepEqual(evaluate({...x,asOf}),expected)
  }
})

test('production window length, including the optional latest settlement', () => {
  const x = feed(-1)
  for (const v of [x.bn,x.by]) {
    v.bars.shift()
    v.rates.shift()
  }
  const before = evaluate(x)
  assert.equal(before.at(-1).signal,-1)
  for (const v of [x.bn,x.by]) {
    v.rates.shift()
    v.rates.push([T,-.03])
  }
  assert.deepEqual(evaluate(x),before)
})

test('a missing earlier funding window cannot initialize an active trend with prior zero', () => {
  const x = feed()
  for (const v of [x.bn,x.by]) v.rates = v.rates.slice(-93)
  assert.throws(() => evaluate(x),/入选历史/)
  const flat = feed(1,1000)
  for (const v of [flat.bn,flat.by]) v.rates = v.rates.slice(-93)
  assert.equal(evaluate(flat).length,1)
  assert.equal(evaluate(flat)[0].signal,0)
})

test('unknown active episode, short history, stale data and gaps pause evaluation', () => {
  assert.throws(() => evaluate(feed(1,0)),/入选历史/)
  for (const change of [
    x => x.bn.bars.splice(0,801),
    x => x.by.rates.splice(0,108),
    x => x.by.bars.splice(0,1),
    x => x.bn.bars.splice(30,1),
    x => x.by.rates.splice(185,1),
    x => x.by.rates.pop(),
    x => x.bn.bars.pop(),
    x => x.bn.bars[9][0]++,
    x => x.by.rates[9][1] = NaN,
    x => x.bn.bars[10][4] = null,
  ]) {
    const x = feed()
    change(x)
    assert.throws(() => evaluate(x))
  }
})
