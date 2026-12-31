// Read-only V23 observations. The browser contacts only the selected exchange.
// Keep intermediate trades out of the immutable origin quote and JSON ledger.
const priorByQuote = new WeakMap()
export function priorQuotes(q) {
  return priorByQuote.get(q) ?? []
}

const liveMarket = (() => {
  const STEP = 300000, COUNT = 1152, WINDOW = 15000, FRESH = 5000, EPS = 1e-8
  const REFRESH_AT = FRESH/2, RECENT = 5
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

  function client(venue, fetcher, requestTimeout = 7000) {
    check(venue === 'okx' || venue === 'bn', '不支持的交易所')
    const okx = venue === 'okx'
    const base = okx ? 'https://www.okx.com/api/v5/' : 'https://fapi.binance.com/fapi/'

    async function get(path) {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), requestTimeout)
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

    function candle(row, closed) {
      check(Array.isArray(row) && row.length >= (okx ? 9 : 8), '五分钟行情字段缺失')
      const t = integer(row[0]) + STEP
      check(okx ? row[8] === (closed ? '1' : '0') : integer(row[6]) === t-1,
        closed ? '等待交易所确认收盘' : '当前等待柱未核验')
      const [open, high, low, close] = row.slice(1,5).map(positive)
      const volume = positive(row[okx ? 6 : 5]) // BTC, not OKX contract units
      const average = positive(row[7]) / volume
      check(low <= Math.min(open,close) && Math.max(open,close) <= high &&
        low-0.01 <= average && average <= high+0.01, '五分钟量价不一致')
      return {t,open,high,low,close,volume}
    }

    async function page(end, count, recent=false) {
      const endpoint = recent ? 'market/candles' : 'market/history-candles'
      const rows = await get(okx ?
        endpoint+'?instId=BTC-USDT-SWAP&bar=5m&after='+end+'&limit='+count :
        'v1/klines?symbol=BTCUSDT&interval=5m&endTime='+(end-1)+'&limit='+count)
      check(Array.isArray(rows) && rows.length === count, '五分钟行情数量不足')
      const bars = rows.map(row => candle(row, true)).sort((a,b) => a.t-b.t)
      check(bars.every((bar,i) => bar.t === end-(count-1-i)*STEP),
        '五分钟行情缺失、重复或过期')
      return bars
    }

    async function activeCandle() {
      const rows = await get(okx ?
        'market/candles?instId=BTC-USDT-SWAP&bar=5m&limit=1' :
        'v1/klines?symbol=BTCUSDT&interval=5m&limit=1')
      check(Array.isArray(rows) && rows.length === 1, '等待柱无成交')
      return candle(rows[0], false)
    }

    function trade(row) {
      check(okx ? row?.instId === 'BTC-USDT-SWAP' :
        row && (row.symbol == null || row.symbol === 'BTCUSDT'), '成交合约不符')
      positive(okx ? row.sz : row.qty)
      return {id: integer(okx ? row.tradeId : row.id), t: integer(okx ? row.ts : row.time),
        price: positive(okx ? row.px : row.price)}
    }

    async function last() {
      // Both routes return individual trades. If the one-row response is ageing,
      // verify against one small page from the very same route and contract.
      const route = okx ? 'market/trades?instId=BTC-USDT-SWAP&limit=' :
        'v1/trades?symbol=BTCUSDT&limit='
      const start = Date.now()
      const rows = await get(route+1)
      let receivedAt = Date.now()
      check(Array.isArray(rows) && rows.length === 1, '无最新逐笔成交')
      let latest = trade(rows[0])
      let prior
      const record = (tick,receivedAt) => ({venue,t:tick.t,price:tick.price,trade_id:tick.id,receivedAt})
      check(start <= receivedAt && receivedAt-start <= FRESH && latest.t <= receivedAt,
        '最新成交时间异常')
      if (receivedAt-latest.t >= REFRESH_AT) {
        const page = await get(route+RECENT)
        const checked = Date.now()
        check(checked >= receivedAt && checked-start <= FRESH, '逐笔核对超时')
        check(Array.isArray(page) && page.length > 0 && page.length <= RECENT, '缺少近期逐笔成交')
        const trades = page.map(trade).sort((a,b) => a.id-b.id)
        check(trades.every((t,i) =>
          (!i || (t.id > trades[i-1].id && t.t >= trades[i-1].t)) &&
          (t.id === latest.id ? t.t === latest.t && t.price === latest.price :
            t.id < latest.id ? t.t <= latest.t : t.t >= latest.t)), '近期逐笔成交不一致')
        const newest = trades.at(-1)
        check(newest.id >= latest.id, '最新成交编号倒退')
        // A still-fresh touch followed by a rebound must not disappear when
        // we replace the original quote. Keep the first receipt per trade ID.
        prior = [record(latest,receivedAt),
          ...trades.filter(t => t.id !== latest.id).map(t => record(t,checked))]
          .filter(t => t.trade_id < newest.id && checked-t.t <= FRESH)
          .sort((a,b) => a.trade_id-b.trade_id)
        latest = newest
        receivedAt = checked
      }
      check(latest.t <= receivedAt && receivedAt-latest.t <= FRESH, '最新成交已过期或时间异常')
      const q = record(latest,receivedAt)
      if (prior?.length) priorByQuote.set(q,Object.freeze(prior.map(t => Object.freeze(t))))
      return q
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
        // Public recent raw trades only. Outside this 1,000-trade page
        // there is no proof; never substitute an aggregate trade or candle.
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

    return {clock, page, pair, last, activeCandle}
  }

  async function snapshot(venue, fetcher, directionOnly=false) {
    const {clock,page} = client(venue, fetcher)
    const before = await clock()
    const end = Math.floor(before.asOf/STEP)*STEP
    // The direction head needs only 288 returns and the initial close.
    // One exact recent page keeps older entry-history failures out of its 90 s window.
    const count = directionOnly ? 289 : COUNT
    const size = directionOnly ? count : (venue === 'okx' ? 100 : 1000)
    const requests = []
    for (let k=0; k<count; k+=size) requests.push([end-k*STEP, Math.min(size,count-k), directionOnly])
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

  function planFields(venue, signal) {
    const plan = signal?.plan ?? signal
    const opened = integer(plan?.entry_open_ms)
    const t = signal.t ?? plan.wait_start
    const side = plan.side, ref = positive(plan.reference), stop = positive(plan.stop)
    check(opened === t+STEP && opened%STEP === 0 && [1,-1].includes(side) &&
      (signal.venue ?? venue) === venue && (plan.venue ?? venue) === venue &&
      (signal.side ?? side) === side &&
      (plan.wait_start ?? t) === t && (signal.observed_ms == null ||
        (signal.observed_ms >= t && signal.observed_ms < opened)) &&
      side*(ref-stop) >= ref*.0015-EPS && side*(ref-stop) <= ref*.0045+EPS, '计划失效或时间、合约不符')
    return {opened,t,side,ref,stop}
  }

  async function path(venue, signal, fetcher, observedQuote) {
    const {activeCandle,last} = client(venue,fetcher)
    const {opened,t,side,stop} = planFields(venue,signal)
    check(t <= Date.now() && Date.now() < opened, '不在等待柱内')
    const [q,bar] = await Promise.all([observedQuote ?? last(),activeCandle()])
    const checkedAt = Date.now()
    check(q.venue === venue && integer(q.trade_id) &&
      t <= integer(q.t) && q.t <= integer(q.receivedAt) &&
      q.receivedAt <= checkedAt && checkedAt-q.t <= FRESH &&
      checkedAt < opened && bar.t === opened, '等待本根新成交或重新核验')
    // An in-progress OHLC snapshot can lag the latest trade. Either observed
    // extreme can invalidate a plan. No touch is provisional until closure.
    const low = Math.min(bar.low, positive(q.price)), high = Math.max(bar.high, +q.price)
    const stopTouched = side*((side === 1 ? low : high)-stop) <= EPS
    return {...q,bar:t,checkedAt,low,high,stopTouched}
  }

  async function settle(venue,dueMs,fetcher) {
    const {pair} = client(venue,fetcher)
    const due = integer(dueMs)
    if (Date.now() < due) return null
    const first = await pair(due)
    const receivedAt = Date.now()
    if (!first || first.t > receivedAt) return null
    return {venue,...first,receivedAt}
  }

  async function confirm(venue, signal, fetcher) {
    const {clock,page,pair} = client(venue, fetcher)
    const {opened,side,ref,stop} = planFields(venue,signal)
    const before = await clock()
    const result = (status, time=before) => ({status, open_ms:opened, checked_ms:time.asOf})
    if (before.asOf < opened) return result('pending_open')
    if (before.asOf > opened+WINDOW) return result('opening_window_elapsed')
    // A confirmed waiting stop is conclusive even if the first trade is
    // missing, delayed or the trade endpoint fails. Do not wait for that call.
    const proof = pair(opened).catch(() => null)
    const [waiting] = await page(opened,1)
    const adverse = side === 1 ? waiting.low : waiting.high
    if (side*(adverse-stop) <= EPS) return result('wait_stop')
    const anchor = await proof
    const after = await clock(before)
    if (after.asOf > opened+WINDOW || after.receivedAt > opened+WINDOW)
      return result('opening_window_elapsed', after)
    if (!anchor || anchor.t > after.asOf || anchor.t > after.receivedAt)
      return result('awaiting_open_evidence', after)
    const status = side*(anchor.price-stop) <= EPS ? 'open_stop' :
      Math.abs(anchor.price-ref) > ref*.0015+EPS ? 'deviation' : 'entry_confirmed'
    return {...result(status,after),open_trade:anchor}
  }

  return {snapshot,confirm,client,path,settle}
})()

/** 1,152 completed 5m bars in close-time order. Both clocks in UTC ms. */
export async function market(venue='okx', fetcher=fetch) {
  return liveMarket.snapshot(venue, fetcher)
}

/** D1 only. Exactly 289 confirmed closes, under the same pre/post clock checks. */
export async function directionMarket(venue='okx', fetcher=fetch) {
  return liveMarket.snapshot(venue, fetcher, true)
}

/** Verify a previously observed signal (or its plan) during T+5's first 15 s. */
export async function opening(venue, plan, fetcher=fetch) {
  return liveMarket.confirm(venue, plan, fetcher)
}

// Coincident ticker and entry requests share a flight, never a completed price.
const inflight = new WeakMap()
/** Latest real trade, no more than five seconds old at reception. */
export async function quote(venue, fetcher=fetch) {
  if (!inflight.has(fetcher)) inflight.set(fetcher,new Map())
  const byVenue = inflight.get(fetcher)
  if (!byVenue.has(venue)) {
    const request = liveMarket.client(venue, fetcher, 2500).last()
      .finally(() => byVenue.delete(venue))
    byVenue.set(venue,request)
  }
  return byVenue.get(venue)
}

/** Same-venue first trade in [due,due+15s], or null if adjacency is unproven.
 * Unlike opening(), delayed lookup is allowed. Its receipt time is not the trade time. */
export async function settlement(venue, dueMs, fetcher=fetch) {
  return liveMarket.settle(venue, dueMs, fetcher)
}

/** Waiting bar only, never a predictive input. No prior-bar price fallback.
 * Optionally pass a fresh quote() result to avoid a second trade request. */
export async function planPath(venue, signal, fetcher=fetch, observedQuote) {
  return liveMarket.path(venue, signal, fetcher, observedQuote)
}
