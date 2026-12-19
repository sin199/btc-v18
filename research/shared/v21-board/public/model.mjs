// V21 R10 000. All timestamps are UTC milliseconds. Funding rates are fractions.
const BAR = 4 * 3600_000
const SLOT = 2 * BAR
const DAY = 3 * SLOT

function history(rows, step, end, name) {
  if (!Array.isArray(rows)) throw new Error(name + '缺失')
  const past = []
  for (const row of rows) {
    if (!Array.isArray(row) || !Number.isSafeInteger(row[0]) || row[0] % step !== 0) {
      throw new Error(name + '时间错位')
    }
    if (row[0] >= end) continue // Unfinished candles and T's settlement are never inputs.
    if (past.length && row[0] !== past.at(-1)[0] + step) throw new Error(name + '时间不连续')
    if (step === BAR) {
      const [, o, h, l, c, v] = row
      if (![o,h,l,c,v].every(Number.isFinite) || l <= 0 || l > Math.min(o,c)
          || h < Math.max(o,c) || v < 0) throw new Error(name + '数据异常')
    } else if (!Number.isFinite(row[1])) throw new Error(name + '数据异常')
    past.push(row)
  }
  if (past.at(-1)?.[0] !== end - step) throw new Error(name + '未更新至所需时点')
  return past
}

// Arithmetic seed followed by the R9 recurrence. Return NaN only before seeding.
function smoother(n, alpha) {
  let count = 0, value = 0
  return x => {
    if (count < n) {
      value += x
      if (++count < n) return NaN
      value /= n
    } else {
      value += alpha * (x - value)
    }
    return value
  }
}

function indicators(bars) {
  const ema = n => smoother(n, 2 / (n + 1))
  const fast = ema(20), mid = ema(50), slow = ema(200)
  const wilder = () => smoother(14, 1/14)
  const tr = wilder(), positive = wilder(), negative = wilder(), strength = wilder()
  const points = new Map()
  for (let i = 0; i < bars.length; i++) {
    const [start,, high, low, close] = bars[i]
    const ema20 = fast(close), ema50 = mid(close), ema200 = slow(close)
    if (!i) continue
    const [,, prevHigh, prevLow, prevClose] = bars[i - 1]
    const up = high - prevHigh, down = prevLow - low
    const atr = tr(Math.max(high,prevClose) - Math.min(low,prevClose))
    const p = positive(up > down && up > 0 ? up : 0)
    const m = negative(down > up && down > 0 ? down : 0)
    if (i < 14) continue
    const plus = atr ? 100*p/atr : 0, minus = atr ? 100*m/atr : 0
    const adx = strength(plus + minus ? 100*Math.abs(plus-minus)/(plus+minus) : 0)
    const t = start + BAR
    if (i >= 199 && t % SLOT === 0) {
      points.set(t, {close, ema20, ema50, ema200, adx, plus, minus})
    }
  }
  return points
}

function direction({close, ema20, ema50, ema200, adx, plus, minus}) {
  if (adx <= 25) return 0
  if (close > ema20 && ema20 > ema50 && ema50 > ema200 && plus > minus) return 1
  if (close < ema20 && ema20 < ema50 && ema50 < ema200 && plus < minus) return -1
  return 0
}

function funding(rates, t) {
  const end = (t - rates[0][0]) / SLOT
  const base = new Float64Array(90)
  for (let i = 0; i < base.length; i++) base[i] = rates[end - 93 + i][1]
  base.sort()
  const normal = (base[44] + base[45]) / 2
  const recent = (rates[end-3][1] + rates[end-2][1] + rates[end-1][1]) / 3
  return recent*10000 - normal*10000
}

const tilt = gap => gap < -1e-10 ? 1 : gap > 1e-10 ? -1 : 0
const agree = (a,b) => a === b ? a : 0

/** Return up to 60 fully reconstructible decisions. Throw on gaps or uncertain latest state. */
export function evaluate(feed) {
  const now = feed?.asOf
  if (!Number.isSafeInteger(now)) throw new Error('交易所时间无效')
  const closed = Math.floor(now / BAR) * BAR
  const latest = Math.floor(now / SLOT) * SLOT
  const [a,b] = ['bn','by'].map(key => {
    const label = key === 'bn' ? '币安' : 'Bybit'
    const bars = history(feed[key]?.bars, BAR, closed, label + '四小时线')
    const rates = history(feed[key]?.rates, SLOT, latest, label + '资金费率')
    if (bars.length < 200 || rates.length < 93) throw new Error(label + '历史不足')
    return {bars, rates, values: indicators(bars)}
  })
  if (a.bars.length !== b.bars.length) throw new Error('两所四小时线未对齐')
  const firstFunded = Math.max(a.rates[0][0], b.rates[0][0]) + 93*SLOT
  const out = []
  let previous, counts
  for (const [t, bn] of a.values) {
    const by = b.values.get(t)
    const trend = agree(direction(bn), direction(by))
    // A trend already active at the left edge may have unseen earlier selections.
    // Establish a known episode only after neutrality or an observed trend change.
    if (!trend || (previous !== undefined && trend !== previous)) {
      counts = {open: 0, midnight: 0}
    }
    previous = trend
    if (t < firstFunded) {
      if (trend) counts = undefined
      continue
    }
    if (!counts) continue
    bn.gap = funding(a.rates, t)
    by.gap = funding(b.rates, t)
    const fund = agree(tilt(bn.gap), tilt(by.gap))
    const window = t % DAY ? 'open' : 'midnight'
    const prior = counts[window]
    const chosen = trend !== 0 && trend === fund
    const signal = window === 'open' && chosen && prior > 0 ? trend : 0
    out.push({t, window, trend, fund, prior, chosen, signal, bn, by})
    if (chosen) counts[window]++
  }
  if (out.at(-1)?.t !== latest) throw new Error('当前趋势缺少可核验的入选历史，请等待趋势重置或补充历史')
  return out.slice(-60)
}
