import test from 'node:test'
import assert from 'node:assert/strict'
import {position, simulate} from './public/paper.mjs'

const t = Date.UTC(2026, 0, 1, 8)
const STEP = 300_000
const at = i => t + i * STEP
const check = (value, expected) => assert.ok(Number.isFinite(value) && Math.abs(value - expected) < 1e-8)
// Expanded round-trip cost, normal R10 fees and slippage.
function amount(side, x, y) {
  return side * 10000 * (y - x) / x * (1 + 10 / 1e8) - 7 * (1 + y / x)
}

function feed(i) {
  return {asOf: at(i), bn: {price: 101, rates: [[t, .005], [at(96), .0001]],
    recent: [[at(1), 100, 101, 99, 101, 4], [at(95), 101, 103, 100, 102, 7]]},
    by: {price: 197, recent: [[at(1), 200, 200, 199, 199, 2]]}}
}

test('latest decision only and no T+5 open until its candle closes', () => {
  const signal = {t, signal: 1}
  assert.equal(position(feed(3), [], 'bn'), null)
  assert.equal(position(feed(3), [{t: at(-96), signal: 1}, {t, signal: 0}], 'bn'), null)
  for (const i of [0, 1, 1.99]) {
    const r = position(feed(i), [signal], 'bn')
    assert.equal(r.status, 'pending')
    assert.equal(r.entry, null)
    assert.equal(r.netBp, null)
  }
  for (const i of [2, 95.99]) {
    const r = position(feed(i), [signal], 'bn')
    assert.equal(r.status, 'open')
    assert.equal(r.exit, 101)
    check(r.netBp, amount(1, 100, 101))
  }
  check(position(feed(2), [{t,signal: -1}], 'by').netBp, amount(-1, 200, 197))
})

test('settle with the exact due rate and the expiry close, never the latest quote', () => {
  for (const signal of [-1, 1]) {
    const f = feed(96)
    const closed = () => position(f, [{t, signal}], 'bn')
    assert.equal(closed().status, 'closed')
    assert.equal(closed().exit, 102)
    assert.match(closed().basis, /近似/)
    check(closed().netBp, amount(signal, 100, 102) - signal * 1.02)
    f.bn.rates.pop()
    assert.equal(closed().status, 'missing')
    assert.equal(closed().netBp, null)
    f.bn.rates.push([at(96), 0])
    check(closed().netBp, amount(signal, 100, 102))
    f.bn.recent[1][5] = 0
    assert.equal(closed().status, 'missing')
    f.asOf = at(2)
    f.bn.price = undefined
    assert.equal(closed().status, 'missing')
    f.bn.price = 99
    f.bn.recent[0][5] = 0
    assert.equal(closed().status, 'missing')
  }
})

function trade(side) {
  const bars = Array.from({length: 168}, () => [100, 100, 100, 100, 1])
  const marks = {entry: 100, exit: 100, funding: -side, funded: -14-side}
  return {t, side, bars, early: {...marks}, late: {...marks}, wait: {...marks}}
}

test('base reproduces recorded fills and all clocks use exact UTC endpoints', () => {
  const r = trade(1)
  r.early.funded = 42
  const before = structuredClone(r)
  assert.equal(simulate(r, 'early', 'base').netBp, 42)
  for (const [clock, start, end] of [['early', 1, 96], ['wait', 49, 96], ['late', 49, 144]]) {
    for (const mode of ['base', 'fixed', 'trail']) {
      const result = simulate(r, clock, mode)
      assert.equal(result.reason, 'expiry')
      assert.equal(result.entryTime, at(start))
      assert.equal(result.exitTime, at(end))
      assert.equal(result.netBp, r[clock].funded)
      assert.equal(result.fundingBp, -1)
      if (mode === 'base') assert.deepEqual(result.stops, [])
    }
  }
  assert.deepEqual(r, before)
})

for (const side of [1, -1]) {
  const stop = 100 - side
  const up = 100 + side
  const level = up * (1 - side * .005)
  const range = (a, b) => [a, Math.max(a, b), Math.min(a, b), b, 1]

  test('fixed touch, gap and stop precedence, side ' + side, () => {
    const r = trade(side)
    r.bars[25] = [100, 101, 99, 100, 1]
    for (const mode of ['fixed', 'trail']) {
      const hit = simulate(r, 'early', mode)
      assert.equal(hit.reason, 'fixed')
      assert.equal(hit.exit, stop)
      assert.equal(hit.exitTime, at(1))
      check(hit.netBp, amount(side, 100, stop))
    }
    r.bars[25][4] = 0
    assert.equal(simulate(r, 'early', 'fixed').reason, 'missing')
    r.bars[25] = range(100, 100)
    r.bars[26] = range(stop - side, stop)
    assert.equal(simulate(r, 'early', 'fixed').exit, stop - side)
    assert.equal(simulate(r, 'wait', 'fixed').reason, 'expiry')
  })

  test('trail activates next bar, persists, skips zero volume, side ' + side, () => {
    const r = trade(side)
    r.bars[25] = range(100, up)
    r.bars[26] = [100, 104, 96, 100, 0]
    r.bars[27] = range(up, up - side * .1)
    r.bars[28] = range(up, level)
    const hit = simulate(r, 'early', 'trail')
    assert.equal(hit.reason, 'trail')
    assert.equal(hit.exitTime, at(4))
    assert.equal(hit.exit, level)
    assert.equal(hit.fundingBp, 0)
    check(hit.netBp, amount(side, 100, level))
    assert.deepEqual(hit.stops.map(x => x[1]), [stop, level, level, level])
    assert.equal(simulate(r, 'early', 'fixed').reason, 'expiry')
  })

  test('settlement survives only when held through T+8h, side ' + side, () => {
    const r = trade(side)
    r.bars[24 + 95] = range(100, stop)
    for (const clock of ['early', 'wait', 'late']) {
      assert.equal(simulate(r, clock, 'fixed').fundingBp, 0)
    }
    r.bars[24 + 95][4] = 0
    assert.equal(simulate(r, 'early', 'fixed').reason, 'missing')
    r.bars[24 + 96] = range(100, stop)
    r.bars = r.bars.map((bar, i) => [at(i - 24), ...bar])
    const hit = simulate(r, 'late', 'fixed')
    assert.equal(hit.exitTime, at(96))
    assert.equal(hit.fundingBp, -side)
    check(hit.netBp, amount(side, 100, stop) - side)
    r.late.funding = null
    assert.equal(simulate(r, 'late', 'fixed').reason, 'missing')
    r.bars[24 + 60][0] += STEP
    assert.equal(simulate(r, 'late', 'fixed').reason, 'missing')
  })
}
