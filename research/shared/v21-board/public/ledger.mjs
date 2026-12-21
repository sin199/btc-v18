import {position} from './paper.mjs'

export const LEDGER_KEY = 'btc-v21-000-paper-ledger-v1'

const STEP = 300_000
const SLOT = 96 * STEP
const MAX_SKEW = 30_000
const VENUES = ['bn', 'by']
const TERMINAL = ['closed', 'expired']
const STATUSES = ['pending', 'open', 'missing', ...TERMINAL]
const SOURCES = ['浏览器', '站内']
const REASONS = ['context', 'trend', 'funding', 'first', 'confirmed', 'watch']

const whole = t => Number.isSafeInteger(t) && t >= 0
const positive = x => Number.isFinite(x) && x > 0
const windowAt = t => t % (3 * SLOT) ? 'open' : 'midnight'
const slotAt = t => Math.floor(t / SLOT) * SLOT
const blank = () => ({version: 1, decisions: []})

function usableBar(row, time) {
  return Array.isArray(row) && row[0] === time && positive(row[1]) &&
    positive(row[4]) && positive(row[5])
}

function venueRecord(t) {
  return {
    status: 'pending', entryTime: t + STEP, due: t + SLOT,
    entry: null, exit: null, exitTime: null, fundingBp: null, netBp: null, basis: '',
    updatedAsOf: null, entryBar: null, dueBar: null, dueRate: null
  }
}

function updateVenue(record, market, asOf, t, side) {
  if (TERMINAL.includes(record.status) || asOf <= record.updatedAsOf) return record
  const {entryTime, due} = record
  const entryBar = record.entryBar ?? (asOf >= entryTime + STEP
    ? market.recent.find(r => usableBar(r, entryTime))?.slice(0, 6) ?? null : null)
  const dueBar = record.dueBar ?? (asOf >= due
    ? market.recent.find(r => usableBar(r, due - STEP))?.slice(0, 6) ?? null : null)
  const dueRate = record.dueRate ?? (asOf >= due
    ? market.rates.find(r => r[0] === due && Number.isFinite(r[1]))?.[1] ?? null : null)
  const oldestCandle = market.recent[0]?.[0]
  const oldestRate = market.rates[0]?.[0]
  const pastWindow = (!entryBar && oldestCandle > entryTime) ||
    (!dueBar && oldestCandle > due - STEP) || (dueRate === null && oldestRate > due)
  const evidence = {updatedAsOf: asOf, entryBar, dueBar, dueRate}
  if (pastWindow) {
    return {...record, ...evidence, status: 'expired', entry: entryBar?.[1] ?? null,
      exit: dueBar?.[4] ?? null, netBp: null, basis: '所需行情已超出可读取的回溯窗口'}
  }

  // Reuse the original V21 pricing and fees. The only candles this function
  // reads are from the venue's verified feed, including previously saved ones.
  const {status, entry, exit, netBp, basis} = position(
    {asOf, venue: {
      price: market.price,
      recent: [entryBar, dueBar].filter(Boolean),
      rates: dueRate === null ? [] : [[due, dueRate]]
    }},
    [{t, signal: side}],
    'venue'
  )
  return {...record, ...evidence, status, entry, exit, netBp, basis,
    exitTime: status === 'closed' ? due : null,
    fundingBp: status === 'closed' ? -side * 10_000 * dueRate * exit / entry : null}
}

function knownTime(asOf, observedAt) {
  return whole(asOf) && whole(observedAt) && Math.abs(asOf - observedAt) <= MAX_SKEW
}

function newDecision(point, asOf, observedAt, source) {
  const t = slotAt(asOf)
  if (point?.t !== t || slotAt(observedAt) !== t || point.window !== windowAt(t) ||
      ![-1, 0, 1].includes(point.signal) || (point.window === 'midnight' && point.signal)) return null
  const side = point.signal
  const kind = !side ? 'watch' : Math.max(asOf, observedAt) < t + STEP ? 'fresh' : 'late'
  const reason = side ? 'confirmed' : point.window === 'midnight' ? 'context' :
    point.trend === 0 ? 'trend' : point.chosen === false ? 'funding' :
    point.prior === 0 ? 'first' : 'watch'
  return {
    t, side, window: point.window, observedAt, feedAsOf: asOf, kind, reason,
    source: SOURCES.includes(source) ? source : '',
    venues: kind === 'fresh' ? {bn: venueRecord(t), by: venueRecord(t)} : null
  }
}

/**
 * Only pass data from a successful live readMarket() call. The reference time
 * is when the caller received that response, never the decision or bar time.
 * Reconciliation works on registered trades, even across a decision boundary.
 */
export function updateLedger(ledger, feed, point, observedAt = Date.now(), source = '') {
  const asOf = feed?.asOf
  if (!knownTime(asOf, observedAt) || !VENUES.every(key =>
    Array.isArray(feed[key]?.recent) && Array.isArray(feed[key]?.rates))) return ledger
  let changed = false
  const decisions = ledger.decisions.map(decision => {
    if (!decision.venues) return decision
    const bn = updateVenue(decision.venues.bn, feed.bn, asOf, decision.t, decision.side)
    const by = updateVenue(decision.venues.by, feed.by, asOf, decision.t, decision.side)
    if (bn === decision.venues.bn && by === decision.venues.by) return decision
    changed = true
    return {...decision, venues: {bn, by}}
  })
  const decision = newDecision(point, asOf, observedAt, source)
  if (decision && !decisions.some(row => row.t === decision.t)) {
    if (decision.venues) {
      for (const venue of VENUES) {
        decision.venues[venue] = updateVenue(decision.venues[venue], feed[venue], asOf,
          decision.t, decision.side)
      }
    }
    decisions.push(decision)
    decisions.sort((a, b) => a.t - b.t)
    changed = true
  }
  return changed ? {...ledger, decisions} : ledger
}

function validVenue(row, t) {
  return row && STATUSES.includes(row.status) && row.entryTime === t + STEP &&
    row.due === t + SLOT && typeof row.basis === 'string' &&
    (row.updatedAsOf === null || whole(row.updatedAsOf)) &&
    (row.entryBar === null || usableBar(row.entryBar, row.entryTime)) &&
    (row.dueBar === null || usableBar(row.dueBar, row.due - STEP)) &&
    (row.dueRate === null || Number.isFinite(row.dueRate)) &&
    (row.entry === null || positive(row.entry)) && (row.exit === null || positive(row.exit)) &&
    (row.netBp === null || Number.isFinite(row.netBp)) &&
    (row.status === 'closed' ? row.exitTime === row.due && Number.isFinite(row.fundingBp) &&
      Number.isFinite(row.netBp) && positive(row.entry) && positive(row.exit) :
      row.exitTime === null && row.fundingBp === null)
}

function validDecision(row, previous) {
  if (!row || !whole(row.t) || row.t % SLOT || row.t <= previous ||
      row.window !== windowAt(row.t) || ![-1, 0, 1].includes(row.side) ||
      (row.reason !== undefined && !REASONS.includes(row.reason)) ||
      (row.source && !SOURCES.includes(row.source)) ||
      !knownTime(row.feedAsOf, row.observedAt) || slotAt(row.feedAsOf) !== row.t ||
      slotAt(row.observedAt) !== row.t) return false
  if (row.side === 0) return row.kind === 'watch' && row.venues === null
  if (row.window === 'midnight') return false
  const fresh = Math.max(row.feedAsOf, row.observedAt) < row.t + STEP
  if (!fresh) return row.kind === 'late' && row.venues === null
  return row.kind === 'fresh' && VENUES.every(venue => validVenue(row.venues?.[venue], row.t))
}

export function loadLedger(storage) {
  let raw
  try {
    raw = storage.getItem(LEDGER_KEY)
  } catch {
    return {ledger: blank(), error: '浏览器本地账本无法读取'}
  }
  if (raw === null) return {ledger: blank(), error: ''}
  try {
    const ledger = JSON.parse(raw)
    if (ledger?.version !== 1 || !Array.isArray(ledger.decisions) ||
        !ledger.decisions.every((row, i, rows) => validDecision(row, i ? rows[i - 1].t : -1)))
      throw Error('Invalid ledger')
    return {ledger, error: ''}
  } catch {
    return {ledger: blank(), error: '浏览器本地账本格式异常，原记录已保留'}
  }
}

function mergeVenue(saved, incoming) {
  if (TERMINAL.includes(saved.status)) return saved
  if (TERMINAL.includes(incoming.status)) return incoming
  return incoming.updatedAsOf > saved.updatedAsOf ? incoming : saved
}

function mergeDecision(saved, incoming) {
  if (!saved) return incoming
  const first = incoming.observedAt < saved.observedAt ? incoming : saved
  if (!saved.venues || !incoming.venues || saved.side !== incoming.side) return first
  return {...first, venues: {
    bn: mergeVenue(saved.venues.bn, incoming.venues.bn),
    by: mergeVenue(saved.venues.by, incoming.venues.by)
  }}
}

// Read again on writes so a stale tab cannot overwrite decisions or completed
// fills already present in this browser. Local storage is not a shared service.
export function saveLedger(storage, ledger) {
  const saved = loadLedger(storage)
  if (saved.error) return {ledger, error: saved.error}
  const bySlot = new Map(saved.ledger.decisions.map(row => [row.t, row]))
  for (const row of ledger.decisions) bySlot.set(row.t, mergeDecision(bySlot.get(row.t), row))
  const merged = {...ledger, decisions: [...bySlot.values()].sort((a, b) => a.t - b.t)}
  try {
    const data = JSON.stringify(merged)
    if (data !== JSON.stringify(saved.ledger)) storage.setItem(LEDGER_KEY, data)
    return {ledger: merged, error: ''}
  } catch {
    return {ledger, error: '浏览器本地账本无法保存'}
  }
}
