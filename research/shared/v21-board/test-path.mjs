import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import test from 'node:test'
import {tradePath} from './public/trade-path.mjs'

const read = name => JSON.parse(readFileSync(new URL('./public/' + name, import.meta.url), 'utf8'))
const tape = read('tape.json')
const rows = read('compare.json')
const STEP = 300_000
const SLOT = 96 * STEP
const near = (got, expected) => assert.ok(Number.isFinite(got) && Math.abs(got - expected) < 1e-8)

test('Binance tape covers 90 UTC days and one preceding day without rounding', () => {
  assert.equal(tape.start, Date.UTC(2026, 8, 16))
  assert.equal(tape.step, STEP)
  assert.equal(tape.bars.length, 91 * 288)
  assert.equal(tape.start + tape.bars.length * STEP, Date.UTC(2026, 11, 16))
  for (const [o,h,l,c,v] of tape.bars) {
    assert.ok([o,h,l,c,v].every(Number.isFinite))
    assert.ok(l > 0 && l <= Math.min(o,c) && Math.max(o,c) <= h && v > 0)
  }
  assert.equal(tape.funding.length, 91 * 3)
  tape.funding.forEach(([time, rate, mark], i) => {
    assert.equal(time, tape.start + (i + 1) * SLOT)
    assert.ok(Number.isFinite(rate) && Number.isFinite(mark) && mark > 0)
  })
})

test('reprice all four versions from candles, settlement marks and two-sided costs', () => {
  assert.deepEqual(new Set(rows.map(r => r.version)), new Set(['V15','V16','V17','V21']))
  let dueAtEntry = 0, dueAtExit = 0
  for (const row of rows) for (const minutes of [30, 60]) {
    const {t, side} = row
    const path = tradePath(tape, row, minutes)
    const {trade, bars} = path
    assert.equal(path.step, STEP)
    assert.equal(path.showMA, false)
    assert.equal(bars.length, 60)
    assert.equal(bars[0][0], t - 48 * STEP)
    assert.equal(bars.at(-1)[0] + STEP, t + 12 * STEP)
    const entryTime = t + STEP, exitTime = t + minutes * 60_000
    const held = bars.filter(([time]) => time >= entryTime && time < exitTime)
    assert.equal(held.length, minutes / 5 - 1)
    const entry = held[0][1], exit = held.at(-1)[4]
    assert.deepEqual(trade, {entryTime, exitTime, entry, exit, exitAtClose: true, stops: []})
    const changes = held.flatMap(b => b.slice(2,4).map(x => side * (x / entry - 1) * 10_000))
    near(path.mfe, Math.max(0, ...changes))
    near(path.mae, Math.min(0, ...changes))
    const gross = side * (exit - entry) / entry * 10_000
    const funding = tape.funding.reduce((total, [time, rate, mark]) =>
      time > entryTime && time <= exitTime ? total - side * 10_000 * rate * mark / entry : total, 0)
    const net = gross * (1 + 5 * 2 / 1e8) - (5 + 2) * (1 + exit / entry) + funding
    const quote = row['m' + minutes]
    near(quote.gross, gross)
    near(quote.funding, funding)
    near(quote.net, net)
    if (entryTime % SLOT === 0) dueAtEntry++
    if (exitTime % SLOT === 0) dueAtExit++
  }
  assert.ok(dueAtEntry > 0 && dueAtExit > 0)
})

function sample() {
  const start = Date.UTC(2026, 9, 1)
  const bars = Array.from({length: 60}, () => [100,100,100,100,1])
  const row = {t: start + 48 * STEP, version: 'V21', side: 1, entry: 100,
    m30: {exit: 100}, m60: {exit: 100}}
  return [{start, step: STEP, bars}, row]
}

test('extremes include entry and exit candles, exclude context and later candles', () => {
  const [data, row] = sample()
  data.bars[48] = [100, 200, 1, 100, 1]
  data.bars[49] = [100, 102, 100, 100, 1]
  data.bars[53] = [100, 100, 99, 100, 1]
  data.bars[54] = [100, 109, 93, 100, 1]
  data.bars[59] = [100, 105, 91, 100, 1]
  for (const side of [1,-1]) {
    const a = tradePath(data, {...row,side}, 30)
    assert.equal(a.mfe, side === 1 ? 200 : 100)
    assert.equal(a.mae, side === 1 ? -100 : -200)
    const b = tradePath(data, {...row,side}, 60)
    assert.equal(b.mfe, 900)
    assert.equal(b.mae, -900)
  }
})

test('prevent mismatched archive, clock or quotes from yielding a plausible path', () => {
  const [data, row] = sample()
  assert.throws(() => tradePath(data, row, 45))
  assert.throws(() => tradePath(data, {...row,t:row.t + 1}, 30))
  assert.throws(() => tradePath(data, {...row,entry: 99}, 30))
  assert.throws(() => tradePath(data, {...row,m60:{exit: 98}}, 60))
  data.bars[49][4] = 0
  assert.throws(() => tradePath(data, row, 30))
})
