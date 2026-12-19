// Read-only paper marks and isolated historical exit scenarios. Times are UTC ms.
const STEP = 300_000
const EPS = 1e-8
const CLOCKS = { early: [1, 96], wait: [49, 96], late: [49, 144] }
const positive = x => Number.isFinite(x) && x > 0

// R10 uses adverse slippage of 2 bp per fill, then 5 bp on each filled notional.
function net(entry, exit, side) {
  const entryFill = entry * (1 + side * .0002)
  const exitFill = exit * (1 - side * .0002)
  return (side * 10_000 * (exitFill - entryFill) - 5 * (entryFill + exitFill)) / entry
}

export function position(feed, points, venue) {
  const point = points.at(-1)
  if (!point?.signal) return null
  const { t, signal: side } = point
  const result = { t, side, status: 'missing', entry: null, exit: null, netBp: null }
  const market = feed?.[venue]
  const now = feed?.asOf
  if (!Number.isFinite(now) || !Number.isFinite(t) || ![1, -1].includes(side)) {
    return { ...result, basis: '决策时间、行情时间或方向不可用' }
  }
  // The T+5 open is published in the closed-bar feed only at T+10.
  if (now < t + 2 * STEP) {
    return { ...result, status: 'pending', basis: '按 T+5 分钟开盘价模拟入场，T+10 分钟收线后可核价' }
  }
  const start = market?.recent?.find(r => r[0] === t + STEP)
  if (!positive(start?.[1]) || !positive(start[5])) {
    return { ...result, basis: '入场开盘价或成交量不可用' }
  }
  const entry = start[1]
  const due = t + 96 * STEP
  if (now < due) {
    const exit = market.price
    if (!positive(exit)) return { ...result, entry, basis: '缺少最新报价' }
    return { ...result, status: 'open', entry, exit, netBp: net(entry, exit, side),
      basis: '按本所最新报价估算平仓，含双边手续费和滑点，未计到期资金费' }
  }
  const last = market.recent.find(r => r[0] === due - STEP)
  if (!positive(last?.[4]) || !positive(last[5])) {
    return { ...result, entry, basis: '到期收盘价或成交量不可用' }
  }
  const exit = last[4]
  const rate = market.rates?.find(r => r[0] === due)?.[1]
  if (!Number.isFinite(rate)) return { ...result, entry, exit, basis: '缺少到期已结算费率' }
  return { ...result, status: 'closed', entry, exit,
    netBp: net(entry, exit, side) - side * 10_000 * rate * exit / entry,
    basis: '按到期收盘价平仓，含双边手续费和滑点，资金费按到期结算费率及收盘价近似标记价估算' }
}

// The archive starts two hours before T. Accept compact OHLCV or timestamped OHLCV.
function candle(trade, i) {
  const bar = trade.bars?.[24 + i]
  if (bar?.length === 5) return bar
  if (bar?.length === 6 && bar[0] === trade.t + i * STEP) return bar.slice(1)
  return null
}

export function simulate(trade, clock, mode) {
  if (!Object.hasOwn(CLOCKS, clock) || !['base', 'fixed', 'trail'].includes(mode)) {
    throw new RangeError('Unknown paper execution clock or exit mode')
  }
  const { t, side } = trade
  const [first, end] = CLOCKS[clock]
  const stops = []
  const missing = { entryTime: t + first * STEP, exitTime: t + end * STEP,
    entry: null, exit: null, reason: 'missing', netBp: null, fundingBp: null, stops }
  if (!Number.isFinite(t) || ![1, -1].includes(side)) return missing

  const original = trade[clock]
  function expiry() {
    if (!positive(original?.entry) || !positive(original.exit) ||
        !Number.isFinite(original.funded) || !Number.isFinite(original.funding)) return missing
    return { ...missing, entry: original.entry, exit: original.exit, reason: 'expiry',
      netBp: original.funded, fundingBp: original.funding }
  }
  if (mode === 'base') return expiry()

  const start = candle(trade, first)
  if (!positive(start?.[0]) || !positive(start[4])) return missing
  const entry = start[0]
  let level = entry * (1 - side * .01)
  let reason = 'fixed'
  for (let i = first; i < end; i++) {
    const bar = candle(trade, i)
    if (!bar) return missing
    const [open, high, low, , volume] = bar
    const time = t + i * STEP
    stops.push([time, level])
    if (volume === 0 && i < end - 1) continue
    if (![open, high, low, volume].every(positive) || low > open || high < open) return missing

    // The stop in force at this bar's open has priority over the bar's new extreme.
    if (side === 1 ? low <= level + EPS : high >= level - EPS) {
      const exit = side === 1 ? Math.min(level, open) : Math.max(level, open)
      // A stop is timestamped at its five-minute bucket, never at a fictitious tick.
      // Only late can still be in the market when the T+8h settlement has passed.
      const fundingBp = i >= 96 ? original?.funding : 0
      if (!Number.isFinite(fundingBp)) return missing
      return { ...missing, exitTime: time, entry, exit, reason,
        netBp: net(entry, exit, side) + fundingBp, fundingBp }
    }

    const extreme = side === 1 ? high : low
    if (mode === 'trail' && i + 1 < end && side * (extreme - entry) >= .01 * entry - EPS) {
      const candidate = extreme * (1 - side * .005)
      if (side * (candidate - level) > 0) {
        level = candidate
        reason = 'trail'
      }
    }
  }
  stops.push([missing.exitTime, level])
  return expiry()
}
