import assert from 'node:assert/strict'
import {test} from 'node:test'
import {LEDGER_KEY, loadLedger, saveLedger, updateLedger} from './public/ledger.mjs'
import {position} from './public/paper.mjs'

const T = Date.UTC(2026, 11, 19, 8)
const STEP = 300_000
const DUE = T + 96 * STEP
const start = T + STEP
const bar = (t, open, close = open) => [t, open, Math.max(open, close), Math.min(open, close), close, 1]
const decision = (t, signal) => ({t, signal, window: new Date(t).getUTCHours() ? 'open' : 'midnight'})
const venue = (asOf, entry, exit, rate) => ({
  price: entry + 1,
  recent: [bar(T - STEP, entry), ...(asOf >= start + STEP ? [bar(start, entry)] : []),
    ...(asOf >= DUE ? [bar(DUE - STEP, exit - 1, exit)] : [])],
  rates: [[T, .0002], ...(asOf >= DUE && rate != null ? [[DUE, rate]] : [])]
})
const feed = (asOf, bnRate = null, byRate = null) => ({
  asOf, bn: venue(asOf, 100, 102, bnRate), by: venue(asOf, 200, 197, byRate)
})
const update = (ledger, x, p, observedAt = x.asOf, source) => updateLedger(ledger, x, p, observedAt, source)
const storage = () => {
  const entries = new Map()
  return {
    getItem: key => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value)
  }
}
const empty = () => loadLedger(storage()).ledger
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-10)

test('early sightings are deduplicated, frozen and held until the entry candle closes', () => {
  const point = decision(T, 1), first = T + 18_000
  const opened = update(empty(), feed(first), point)
  const row = opened.decisions[0]
  assert.equal(row.kind, 'fresh')
  assert.equal(row.observedAt, first)
  assert.equal(row.feedAsOf, first)
  assert.equal(row.venues.bn.status, 'pending')
  assert.equal(row.venues.by.entry, null)
  assert.strictEqual(update(opened, feed(first), point), opened)
  const stillPending = update(opened, feed(T + STEP), point)
  assert.equal(stillPending.decisions[0].venues.bn.status, 'pending')
  const eligible = feed(T + 2 * STEP)
  const updated = update(stillPending, eligible, decision(T, -1))
  assert.equal(updated.decisions.length, 1)
  const result = updated.decisions[0]
  assert.equal(result.side, 1)
  assert.equal(result.observedAt, first)
  assert.equal(result.venues.bn.status, 'open')
  assert.equal(result.venues.bn.entry, 100)
  assert.equal(result.venues.by.entry, 200)
  assert.equal(result.venues.bn.exitTime, null)
  assert.equal(result.venues.bn.fundingBp, null)
  near(result.venues.by.netBp, position(eligible, [point], 'by').netBp)
  assert.equal(opened.decisions[0].venues.by.status, 'pending')
})

test('a signal first seen at or after entry time is recorded without a position', () => {
  for (const offset of [0, STEP, 3 * STEP]) {
    const now = start + offset
    const seen = update(empty(), feed(now), decision(T, -1))
    const record = seen.decisions[0]
    assert.equal(record.kind, 'late')
    assert.equal(record.venues, null)
    assert.equal(record.side, -1)
    assert.strictEqual(update(seen, feed(now + 1000), decision(T, -1)), seen)
  }
  // The request started before the cutoff but the result arrived afterwards.
  const edge = update(empty(), feed(start - 2_000), decision(T, -1), start + 2_000)
  assert.equal(edge.decisions[0].kind, 'late')
  const exchangeAhead = update(empty(), feed(start + 3000), decision(T, -1), start - 2000)
  assert.equal(exchangeAhead.decisions[0].kind, 'late')
})

test('only the current observed slot is accepted, including a no-signal slot', () => {
  const ledger = empty()
  const after = DUE + 20_000
  assert.strictEqual(update(ledger, feed(T + 20_000), decision(T, 1), after), ledger)
  assert.strictEqual(update(ledger, feed(after), decision(T, 1)), ledger)
  assert.strictEqual(update(ledger, feed(T + 1_000), decision(T, 1), T + 60_000), ledger)
  assert.strictEqual(update(ledger, feed(DUE - 2_000), decision(T, 1), DUE + 2_000), ledger)
  const observed = update(ledger, feed(after), {...decision(DUE, 0), trend: 0}, after, '站内')
  assert.equal(observed.decisions.length, 1)
  assert.deepEqual(observed.decisions[0], {
    t: DUE, side: 0, window: 'open', observedAt: after, feedAsOf: after,
    kind: 'watch', reason: 'trend', source: '站内', venues: null
  })
  assert.strictEqual(update(observed, feed(after + 1_000), decision(DUE, 1)), observed)
  const midnight = DUE + 96 * STEP
  assert.strictEqual(update(observed, feed(midnight + 1_000), decision(midnight, -1)), observed)
  const then = update(observed, feed(midnight + 2_000), decision(midnight, 0))
  assert.equal(then.decisions[1].window, 'midnight')
  assert.equal(then.decisions[1].kind, 'watch')
})

test('registered positions settle across decision change with original per-venue costs and funding', () => {
  const point = decision(T, -1)
  const initiallySeen = update(empty(), feed(T + 2000), point)
  // The page can miss the in-position update. Entry and exit are recovered
  // from verified candles only for the signal recorded before entry.
  const laterFeed = feed(DUE + 20_000, .0001, -.0003)
  const later = update(initiallySeen, laterFeed, decision(DUE, 1))
  assert.equal(later.decisions.length, 2)
  assert.equal(later.decisions[1].kind, 'fresh')
  assert.equal(later.decisions[1].venues.bn.status, 'pending')
  for (const key of ['bn', 'by']) {
    const actual = later.decisions[0].venues[key]
    const expected = position(laterFeed, [point], key)
    for (const k of ['status', 'entry', 'exit', 'netBp']) assert.equal(actual[k], expected[k])
    assert.equal(actual.exitTime, DUE)
    near(actual.fundingBp, 10_000 * actual.dueRate * actual.exit / actual.entry)
  }
})

test('missing funding recovers independently and closed records remain frozen', () => {
  const point = decision(T, 1)
  const before = update(empty(), feed(T + 1200), point)
  const firstDue = update(before, feed(DUE + 20_000, 0, null), decision(DUE, 0))
  const {bn, by} = firstDue.decisions[0].venues
  assert.equal(bn.status, 'closed')
  assert.equal(bn.fundingBp, -0)
  assert.equal(by.status, 'missing')
  assert.equal(by.exitTime, null)
  assert.equal(by.netBp, null)
  assert.equal(by.exit, 197)
  assert.match(by.basis, /结算费率/)
  const recoveredFeed = feed(DUE + 600_000, .001, -.0001)
  // The previously confirmed entry and expiry price survive an archive change.
  recoveredFeed.by.recent = [bar(DUE + STEP, 199)]
  const recovered = update(firstDue, recoveredFeed, decision(DUE, 0))
  assert.strictEqual(recovered.decisions[0].venues.bn, bn)
  const fixed = recovered.decisions[0].venues.by
  assert.equal(fixed.status, 'closed')
  assert.equal(fixed.entry, 200)
  assert.equal(fixed.exit, 197)
  assert.equal(fixed.exitTime, DUE)
  assert.ok(fixed.fundingBp > 0)
  assert.strictEqual(update(recovered, feed(DUE + 20_000), decision(DUE, 0)), recovered)
})

test('loss of the original candle window expires an unpriceable recorded signal', () => {
  const initial = update(empty(), feed(T + 1200), decision(T, 1))
  const now = DUE + STEP * 600
  const x = feed(now, .0001, .0002)
  x.bn.recent = x.by.recent = [bar(DUE + STEP, 104)]
  const missing = update(initial, x, null)
  assert.equal(missing.decisions[0].venues.by.status, 'expired')
  assert.equal(missing.decisions[0].venues.by.netBp, null)
  assert.equal(missing.decisions[0].venues.by.exitTime, null)
  assert.equal(missing.decisions.length, 1)
  const newer = update(missing, feed(now + STEP, .01, .01), null)
  assert.strictEqual(newer, missing)
})

test('a delayed response does not move an open mark backwards', () => {
  const point = decision(T, 1)
  const initial = update(empty(), feed(T + 1200), point)
  const latestFeed = feed(start + 2 * STEP)
  latestFeed.bn.price = 110
  const latest = update(initial, latestFeed, point)
  const older = update(latest, feed(start + STEP), point)
  assert.strictEqual(older, latest)
  assert.equal(older.decisions[0].venues.bn.exit, 110)
})

test('save and reload retain evidence; reloading and repeated refresh do not duplicate rows', () => {
  const local = storage()
  const point = decision(T, 1)
  const observed = update(loadLedger(local).ledger, feed(T + 1000), point)
  assert.equal(saveLedger(local, observed).error, '')
  const restored = loadLedger(local)
  assert.equal(restored.error, '')
  assert.deepEqual(restored.ledger, observed)
  assert.strictEqual(update(restored.ledger, feed(T + 1000), point), restored.ledger)
  const final = update(restored.ledger, feed(DUE + 1000, .0001, .0001), decision(DUE, 0))
  assert.equal(saveLedger(local, final).error, '')
  const finalReloaded = loadLedger(local)
  assert.equal(finalReloaded.ledger.decisions.length, 2)
  assert.equal(finalReloaded.ledger.decisions[0].venues.bn.status, 'closed')
  assert.equal(finalReloaded.ledger.decisions[0].venues.bn.exitTime, DUE)
  assert.equal(finalReloaded.ledger.decisions[0].venues.bn.dueRate, .0001)
})

test('a stale tab preserves separate slots and settled values already stored', () => {
  const local = storage()
  const firstPoint = decision(T, 1)
  const early = update(empty(), feed(T + 1000), firstPoint)
  const newer = update(early, feed(DUE + 10_000, .0001, .0001), decision(DUE, 0))
  assert.equal(saveLedger(local, newer).error, '')
  const stale = update(early, feed(start + STEP), firstPoint)
  const decisionLater = decision(DUE + 96 * STEP, 0)
  const other = update(stale, feed(decisionLater.t + 1000, .001, .001), decisionLater)
  const combined = saveLedger(local, other)
  assert.equal(combined.error, '')
  assert.deepEqual(combined.ledger.decisions.map(r => r.t), [T, DUE, decisionLater.t])
  assert.deepEqual(combined.ledger.decisions[0], newer.decisions[0])
  assert.deepEqual(loadLedger(local).ledger, combined.ledger)
})

test('storage failures surface without clearing memory or corrupt stored data', () => {
  const local = storage()
  const row = update(empty(), feed(T + 1000), decision(T, 1))
  for (const raw of ['not JSON', '{"version":2,"decisions":[]}', '{"version":1,"decisions":[null]}']) {
    local.setItem(LEDGER_KEY, raw)
    assert.ok(loadLedger(local).error)
    const save = saveLedger(local, row)
    assert.ok(save.error)
    assert.strictEqual(save.ledger, row)
    assert.equal(local.getItem(LEDGER_KEY), raw)
  }
  const quota = {getItem: () => null, setItem: () => { throw Error('quota') }}
  assert.match(saveLedger(quota, row).error, /无法保存/)
  const blocked = {getItem: () => { throw Error('blocked') }}
  assert.match(saveLedger(blocked, row).error, /无法读取/)
})
