// Display completed Binance candles around an already frozen decision.
const STEP = 300_000
const BEFORE = 48
const AFTER = 12

export function tradePath(tape, row, minutes) {
  if (![30, 60].includes(minutes)) throw new RangeError('仅支持 30 或 60 分钟回放')
  const {t, side} = row
  const index = (t - tape.start) / STEP
  if (tape.step !== STEP || !Number.isSafeInteger(tape.start) || tape.start % STEP ||
      !Number.isSafeInteger(t) || !Number.isInteger(index) || ![1, -1].includes(side) ||
      !Array.isArray(tape.bars) || index < BEFORE || index + AFTER > tape.bars.length) {
    throw new RangeError('信号时间、方向或五分钟行情范围无效')
  }

  // The second half hour is chart context only when viewing a 30-minute exit.
  const bars = tape.bars.slice(index - BEFORE, index + AFTER).map((bar, i) => {
    if (!Array.isArray(bar) || bar.length !== 5 || !bar.every(Number.isFinite)) {
      throw new Error('五分钟行情字段缺失')
    }
    const [o, h, l, c, v] = bar
    if (l <= 0 || l > Math.min(o, c) || h < Math.max(o, c) || v <= 0) {
      throw new Error('五分钟行情价格或成交量无效')
    }
    return [t + (i - BEFORE) * STEP, ...bar]
  })
  const held = bars.slice(BEFORE + 1, BEFORE + minutes / 5)
  const entry = held[0][1]
  const exit = held.at(-1)[4]
  const quote = row['m' + minutes]
  if (entry !== row.entry || exit !== quote?.exit) throw new Error('成交价与五分钟归档不一致')

  let mfe = 0, mae = 0
  for (const [, , high, low] of held) {
    const up = side * (high - entry) * 10_000 / entry
    const down = side * (low - entry) * 10_000 / entry
    mfe = Math.max(mfe, up, down)
    mae = Math.min(mae, up, down)
  }
  const trade = {entryTime: t + STEP, exitTime: t + minutes * 60_000,
    entry, exit, exitAtClose: true, stops: []}
  return {bars, step: STEP, showMA: false, trade, mfe, mae: mae || 0}
}
