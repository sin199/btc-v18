// Read-only V23 observations. The browser contacts only the selected exchange.
const liveMarket = (() => {
  const STEP = 300000, COUNT = 1152, WINDOW = 15000, EPS = 1e-8
  function check(ok, reason) {
    if (!ok) throw new Error(reason)
  }
  function positive(x) {
    check((typeof x === 'number' || (typeof x === 'string' && /^\d+(?:\.\d+)?$/.test(x))) &&
      Number.isFinite(+x) && +x > 0, '交易所返回无效数值')
    return +x
  }
  function integer(x) {
    check(Number.isSafeInteger(positive(x)), '交易所时间或成交编号无效')
    return +x
  }

  function client(venue, fetcher) {
    check(venue === 'okx' || venue === 'bn', '不支持的交易所')
    const okx = venue === 'okx'
    const base = okx ? 'https://www.okx.com/api/v5/' : 'https://fapi.binance.com/fapi/'

    async function get(path) {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), 7000)
      try {
        const res = await fetcher(base + path, {signal: controller.signal, cache: 'no-store',
          credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'})
        check(res.ok && !res.redirected, '行情接口 HTTP ' + res.status)
        const data = await res.json()
        if (!okx) {
          check(data && data.code == null, '币安行情接口异常')
          return data
        }
        check(data?.code === '0' && Array.isArray(data.data), 'OKX 行情接口异常')
        return data.data
      } finally {
        clearTimeout(timer)
      }
    }

    async function clock(previous) {
      const start = Date.now()
      const data = await get(okx ? 'public/time' : 'v1/time')
      const receivedAt = Date.now()
      if (okx) check(data.length === 1, '交易所校时异常')
      const asOf = integer(okx ? data[0].ts : data.serverTime)
      check(receivedAt >= start && receivedAt-start <= 5000 &&
        asOf >= start-2000 && asOf <= receivedAt+2000, '交易所校时失败，请检查设备时间和网络')
      if (previous) {
        check(asOf >= previous.asOf && start >= previous.receivedAt &&
          (asOf > previous.asOf || receivedAt-previous.receivedAt < 1000), '交易所时间倒退或缓存过期')
      }
      return {asOf, receivedAt}
    }

    async function page(end, count) {
      const rows = await get(okx ?
        'market/history-candles?instId=BTC-USDT-SWAP&bar=5m&after='+end+'&limit='+count :
        'v1/klines?symbol=BTCUSDT&interval=5m&endTime='+(end-1)+'&limit='+count)
      check(Array.isArray(rows) && rows.length === count, '五分钟行情数量不足')
      const bars = rows.map(row => {
        check(Array.isArray(row) && row.length >= (okx ? 9 : 8), '五分钟行情字段缺失')
        const t = integer(row[0]) + STEP
        check(okx ? row[8] === '1' : integer(row[6]) === t-1, '等待交易所确认收盘')
        const [open, high, low, close] = row.slice(1,5).map(positive)
        const volume = positive(row[okx ? 6 : 5]) // BTC, not OKX contract units
        const average = positive(row[7]) / volume
        check(low <= Math.min(open,close) && Math.max(open,close) <= high &&
          low-0.01 <= average && average <= high+0.01, '五分钟量价不一致')
        return {t,open,high,low,close,volume}
      }).sort((a,b) => a.t-b.t)
      check(bars.every((bar,i) => bar.t === end-(count-1-i)*STEP),
        '五分钟行情缺失、重复或过期')
      return bars
    }

    function trade(row) {
      check(okx ? row?.instId === 'BTC-USDT-SWAP' :
        row && (row.symbol == null || row.symbol === 'BTCUSDT'), '成交合约不符')
      positive(okx ? row.sz : row.qty)
      return {id: integer(okx ? row.tradeId : row.id), t: integer(okx ? row.ts : row.time),
        price: positive(okx ? row.px : row.price)}
    }

    async function pair(opened) {
      let anchor, rows
      if (okx) {
        const path = 'market/history-trades?instId=BTC-USDT-SWAP&type='
        const prior = await get(path+'2&after='+opened+'&limit=1')
        if (prior.length !== 1) return null
        anchor = trade(prior[0])
        if (anchor.t >= opened || !Number.isSafeInteger(anchor.id+2)) return null
        rows = await get(path+'1&after='+(anchor.id+2)+'&limit=2')
        if (rows.length !== 2) return null
      } else {
        rows = await get('v1/trades?symbol=BTCUSDT&limit=1000')
      }
      check(Array.isArray(rows), '成交序列无效')
      const trades = rows.map(trade).sort((a,b) => a.id-b.id)
      if (trades.some((b,i) => i && (b.id <= trades[i-1].id || b.t < trades[i-1].t))) return null
      const i = trades.findIndex(x => x.t >= opened)
      if (i < 1) return null
      const prev = trades[i-1], first = trades[i]
      if (first.id !== prev.id+1 || first.t > opened+WINDOW) return null
      if (anchor && (prev.id !== anchor.id || prev.t !== anchor.t || prev.price !== anchor.price)) return null
      return {t:first.t, price:first.price, trade_id:first.id,
        previous_trade_id:prev.id, previous_t:prev.t}
    }

    return {clock, page, pair}
  }

  async function snapshot(venue, fetcher) {
    const {clock,page} = client(venue, fetcher)
    const before = await clock()
    const end = Math.floor(before.asOf/STEP)*STEP
    const size = venue === 'okx' ? 100 : 1000
    const requests = []
    for (let k=0; k<COUNT; k+=size) requests.push([end-k*STEP, Math.min(size,COUNT-k)])
    const chunks = []
    // Bound concurrency on mobile. Each page has its own exact expected interval.
    for (let j=0; j<requests.length; j+=4)
      chunks.push(...await Promise.all(requests.slice(j,j+4).map(args => page(...args))))
    const bars = chunks.reverse().flat()
    const after = await clock(before)
    check(after.asOf < end+STEP && after.receivedAt >= end && after.receivedAt < end+STEP,
      '采集跨越收盘，请刷新行情')
    return {venue, ...after, bars}
  }

  async function confirm(venue, signal, fetcher) {
    const {clock,page,pair} = client(venue, fetcher)
    const plan = signal?.plan ?? signal
    const opened = integer(plan?.entry_open_ms)
    const t = signal.t ?? plan.wait_start
    const side = plan.side, ref = positive(plan.reference), stop = positive(plan.stop)
    check(opened === t+STEP && opened%STEP === 0 && [1,-1].includes(side) &&
      (signal.venue ?? venue) === venue && (signal.side ?? side) === side &&
      (plan.wait_start ?? t) === t && (signal.observed_ms == null ||
        (signal.observed_ms >= t && signal.observed_ms < opened)) &&
      side*(ref-stop) >= ref*.0015-EPS && side*(ref-stop) <= ref*.0045+EPS, '计划失效或时间、合约不符')
    const before = await clock()
    const result = (status, time=before) => ({status, open_ms:opened, checked_ms:time.asOf})
    if (before.asOf < opened) return result('pending_open')
    if (before.asOf > opened+WINDOW) return result('opening_window_elapsed')
    const [[waiting], anchor] = await Promise.all([page(opened,1), pair(opened)])
    const after = await clock(before)
    if (after.asOf > opened+WINDOW || after.receivedAt > opened+WINDOW)
      return result('opening_window_elapsed', after)
    if (!anchor || anchor.t > after.asOf) return result('awaiting_open_evidence', after)
    const adverse = side === 1 ? waiting.low : waiting.high
    const status = side*(adverse-stop) <= EPS ? 'wait_stop' :
      side*(anchor.price-stop) <= EPS ? 'open_stop' :
      Math.abs(anchor.price-ref) > ref*.0015+EPS ? 'deviation' : 'entry_confirmed'
    return {...result(status,after),open_trade:anchor}
  }

  return {snapshot,confirm}
})()

/** 1,152 completed 5m bars in close-time order. Both clocks in UTC ms. */
export async function market(venue='okx', fetcher=fetch) {
  return liveMarket.snapshot(venue, fetcher)
}

/** Verify a previously observed signal (or its plan) during T+5's first 15 s. */
export async function opening(venue, plan, fetcher=fetch) {
  return liveMarket.confirm(venue, plan, fetcher)
}
