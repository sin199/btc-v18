// Read-only V23 observations from the official exchange endpoints.
// Keep intermediate trades out of the immutable origin quote and JSON ledger.
const priorByQuote = new WeakMap()
export function priorQuotes(q) {
  return priorByQuote.get(q) ?? []
}

const clocks = new WeakMap()
const CLOCK_LIFETIME = 90000
const MAX_CLOCK_SKEW = 2000
const mark = () => ({device:Date.now(), monotonic:performance.now()})

function clockState(venue, fetcher) {
  if (!clocks.has(fetcher)) clocks.set(fetcher,new Map())
  const venues = clocks.get(fetcher)
  if (!venues.has(venue)) venues.set(venue,{})
  return venues.get(venue)
}

function projectedTime(sample, at) {
  if (!sample) return null
  const elapsed = at.monotonic-sample.read.monotonic
  const wallElapsed = at.device-sample.read.device
  // Sleep or a manual clock change can take the wall and monotonic clocks
  // out of agreement. The next request must resync before accepting a price.
  if (elapsed < 0 || elapsed > CLOCK_LIFETIME || Math.abs(wallElapsed-elapsed) > 500) return null
  return Math.round(sample.asOf+sample.rtt/2+elapsed)
}

export function exchangeTime(venue, fetcher=fetch) {
  return projectedTime(clockState(venue,fetcher).sample,mark())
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
    const timing = clockState(venue,fetcher)

    async function get(path) {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), requestTimeout)
      try {
        const res = await fetcher(base + path, {signal: controller.signal, cache: 'no-store',
          credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'})
        if (!res.ok || res.redirected) {
          const err = new Error('行情接口 HTTP ' + res.status)
          err.status = res.status
          throw err
        }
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
      const start = mark()
      const data = await get(okx ? 'public/time' : 'v1/time')
      const read = mark(), rtt = read.monotonic-start.monotonic
      if (okx) check(data.length === 1, '交易所校时异常')
      const asOf = integer(okx ? data[0].ts : data.serverTime)
      check(rtt >= 0 && rtt <= 2500 && Math.abs(read.device-start.device-rtt) <= 250 &&
        asOf >= start.device-MAX_CLOCK_SKEW && asOf <= read.device+MAX_CLOCK_SKEW,
        '交易所校时失败，请检查设备自动时间或网络')
      if (previous) {
        check(asOf >= previous.asOf && start.monotonic >= previous.read.monotonic &&
          (asOf > previous.asOf || read.monotonic-previous.read.monotonic < 1000),
          '交易所时间倒退或缓存过期')
      }
      const sample = {asOf,start,read,rtt}
      // Concurrent candle requests can complete out of order.
      const saved = timing.sample
      if (projectedTime(saved,read) === null || asOf > saved.asOf) timing.sample = sample
      return {...sample,receivedAt:projectedTime(sample,read)}
    }

    async function syncClock(reserve=0) {
      const at = mark()
      // A valid sample can expire while the trade page is in flight.
      if (projectedTime(timing.sample,at) !== null &&
          at.monotonic-timing.sample.read.monotonic <= CLOCK_LIFETIME-reserve) return
      timing.sync ??= clock().finally(() => { timing.sync = null })
      await timing.sync
    }

    function stamped(at) {
      const sample = timing.sample
      const receivedAt = projectedTime(sample,at)
      check(receivedAt !== null, '设备时间已变化，正在重新校时')
      return {receivedAt,clock:{
        deviceReceivedAt:at.device, serverAt:sample.asOf,
        deviceClockSentAt:sample.start.device, deviceClockReceivedAt:sample.read.device,
        roundTripMs:Math.round(sample.rtt),
      }}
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

    function tradePage(rows,depth) {
      check(Array.isArray(rows) && rows.length>0 && rows.length<=depth, '缺少近期逐笔成交')
      const page = rows.map(trade).sort((a,b) => a.id-b.id)
      check(page.every((t,i) => !i || (t.id>page[i-1].id && t.t>=page[i-1].t)),
        '近期逐笔成交不一致')
      return page
    }

    async function last(depth=1) {
      // Existing consumers can still request one tick. The foreground view
      // asks for a short, bounded raw trade page so a rebound cannot hide a
      // touch we actually received. Unseen IDs never imply a price or fill.
      check([1,20,100].includes(depth), '逐笔页深度不符')
      const route = okx ? 'market/trades?instId=BTC-USDT-SWAP&limit=' :
        'v1/trades?symbol=BTCUSDT&limit='
      await syncClock(FRESH+1000)
      const start = mark()
      let rows
      try {
        rows = await get(route+depth)
      } catch (error) {
        // A temporary server error or an aborted page may leave no evidence.
        // Retry a single raw trade once. Never retry access denial, rate limits,
        // malformed responses, symbol conflicts or inconsistent timestamps here.
        if (depth===1 || !([502,503,504].includes(error.status) || error.name==='AbortError') ||
            mark().monotonic-start.monotonic>FRESH-1000) throw error
        depth = 1
        rows = await get(route+depth)
      }
      const firstRead = mark()
      check(firstRead.monotonic-start.monotonic <= FRESH, '最新逐笔响应超时')
      const firstPage = tradePage(rows,depth)
      let stamp = stamped(firstRead)
      let latest = firstPage.at(-1)
      const record = (tick,evidence) => ({venue,t:tick.t,price:tick.price,trade_id:tick.id,...evidence})
      const seen = new Map(firstPage.map(x=>[x.id,record(x,stamp)]))
      if (latest.t > stamp.receivedAt || stamp.receivedAt-latest.t >= REFRESH_AT) {
        const more = await get(route+RECENT)
        const checked = mark()
        check(checked.monotonic-start.monotonic <= FRESH, '逐笔核对超时')
        let verified = stamped(checked)
        const trades = tradePage(more,RECENT)
        const newest = trades.at(-1)
        check(newest.id >= latest.id, '最新成交编号倒退')
        if (newest.t > verified.receivedAt) {
          const proof = await clock()
          const validated = mark()
          check(validated.monotonic-start.monotonic <= FRESH, '逐笔核对超时')
          check(newest.t <= proof.asOf, '逐笔时间超前，交易所尚未确认该成交时间')
          verified = stamped(validated)
          verified.clock.tradePageDeviceReceivedAt = checked.device
        }
        for (const tick of trades) {
          const old = seen.get(tick.id)
          check(!old || (tick.t===old.t && tick.price===old.price), '近期逐笔成交不一致')
          if (!old || old.t>old.receivedAt) seen.set(tick.id,record(tick,verified))
        }
        latest = newest
        stamp = verified
      }
      check(latest.t <= stamp.receivedAt, '逐笔时间超前，正在核对交易所时间')
      check(stamp.receivedAt-latest.t <= FRESH, '最新逐笔已超过五秒')
      const ordered = [...seen.values()].sort((a,b)=>a.trade_id-b.trade_id)
      check(ordered.every((t,i)=>!i || t.t>=ordered[i-1].t), '近期逐笔成交不一致')
      const prior = ordered.filter(t=>t.trade_id<latest.id && t.t<=t.receivedAt && stamp.receivedAt-t.t<=FRESH)
      const q = record(latest,stamp)
      if (prior.length) priorByQuote.set(q,Object.freeze(prior.map(t=>Object.freeze(t))))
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

    return {clock, syncClock, stamped, page, pair, last, activeCandle}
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
    return {venue,asOf:after.asOf,receivedAt:after.receivedAt,bars}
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
    const {activeCandle,last,syncClock,stamped} = client(venue,fetcher)
    const {opened,t,side,stop} = planFields(venue,signal)
    await syncClock()
    const now = stamped(mark()).receivedAt
    check(t <= now && now < opened, '不在等待柱内')
    const [q,bar] = await Promise.all([observedQuote ?? last(),activeCandle()])
    const checkedAt = stamped(mark()).receivedAt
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
    const {pair,syncClock,stamped} = client(venue,fetcher)
    const due = integer(dueMs)
    await syncClock()
    if (stamped(mark()).receivedAt < due) return null
    const first = await pair(due)
    const {receivedAt,clock} = stamped(mark())
    if (!first || first.t > receivedAt) return null
    return {venue,...first,receivedAt,clock}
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
export async function quote(venue, fetcher=fetch, depth=1) {
  if (!inflight.has(fetcher)) inflight.set(fetcher,new Map())
  const byVenue = inflight.get(fetcher)
  if (!byVenue.has(venue)) {
    const request = liveMarket.client(venue, fetcher, 2500).last(depth)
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
