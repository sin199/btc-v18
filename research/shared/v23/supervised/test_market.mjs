// Node-only synthetic exchange responses. No real network, model or signal records.
import assert from 'node:assert/strict'
import {market, directionMarket, opening, planPath, quote, priorQuotes, settlement, exchangeTime} from './live/market.mjs'

const step = 300000, bar = 1798528500000, opened = bar + step
const original = Date.now
const originalPerformance = Object.getOwnPropertyDescriptor(globalThis,'performance')
let now, frozenMonotonic
Date.now = () => now
Object.defineProperty(globalThis,'performance',{configurable:true,value:{now:()=>frozenMonotonic ?? now}})
const withoutClock = ({clock,...rest}) => rest

function plan(side=1) {
  return {side,reference:100,stop:100-side*.2,wait_start:bar,entry_open_ms:opened}
}

function client(venue, opts={}) {
  const okx = venue==='okx'
  const due = opts.due ?? opened
  const tick = (n,t,price=100) => okx ?
    {instId:opts.wrong?'BTC-USDT':'BTC-USDT-SWAP',tradeId:String(n),px:String(price),ts:String(t),sz:'1'} :
    {id:n,price:String(price),time:t,qty:'1',...(opts.wrong?{symbol:'BTCUSD'}:{})}
  const prior = tick(51, due-1), first = tick(opts.gap ? 53 : 52, due+(opts.delay ?? 0), opts.entry)
  function candle(t, closed) {
    const prices = [t,100,opts.high??100.1,opts.low??99.9,100]
    return okx ? [...prices,100,1,100,closed?'1':'0'] : [...prices,1,t+step-1,100]
  }
  return async (url, config) => {
    const {pathname,searchParams:p,hostname}=new URL(url)
    assert.equal(config.credentials,'omit')
    assert.equal(config.cache,'no-store')
    assert.equal(config.redirect,'error')
    assert.equal(hostname,okx?'www.okx.com':'fapi.binance.com')
    const json=data=>Response.json(okx?{code:'0',data}:data)
    if (pathname.endsWith('/time')) {
      const time=now+(opts.skew ?? 0)
      return json(okx?[{ts:time}]:{serverTime:time})
    }
    assert.equal(p.get(okx?'instId':'symbol'),okx?'BTC-USDT-SWAP':'BTCUSDT')
    const limit=+p.get('limit')
    if(pathname.endsWith('/trades') && [1,5].includes(limit)) {
      if(opts.noQuote) throw Error('unexpected second request')
      return json([tick(7,opts.at??now-200,opts.price)])
    }
    if(pathname.endsWith('candles')||pathname.endsWith('klines')) {
      const t=+(p.get('after')??0)||(+p.get('endTime')+1)
      if (t===1) return json([candle(opts.candleT??bar,false)])
      return json(Array.from({length:limit},(_,i)=>candle(t-(i+1)*step,true)))
    }
    assert.equal(pathname,okx?'/api/v5/market/history-trades':'/fapi/v1/trades')
    if(opts.offline) throw Error('trade API unavailable')
    if(opts.missing) return json([])
    if(okx&&p.get('type')==='2') {
      assert.equal(+p.get('after'),due)
      return json([prior])
    }
    if(okx) {
      assert.equal(p.get('type'),'1')
      assert.equal(+p.get('after'),53)
      assert.equal(limit,2)
    } else assert.equal(limit,1000)
    return json([first,prior])
  }
}

// Ticker and condition jobs may coincide. A stale but successful one-row
// response permits one recent-trade lookup, never a switch of venue or symbol.
async function testFreshQuote(venue) {
  const okx=venue==='okx'
  const tick=(n,t,price=100)=>okx ?
    {instId:'BTC-USDT-SWAP',tradeId:String(n),px:String(price),ts:String(t),sz:'1'} :
    {id:n,price:String(price),time:t,qty:'1'}
  const base=now
  const req=[]
  let first=tick(20,base-4300)
  let more=[tick(21,base-200,101),tick(22,base-200,102)]
  let lag=0
  const fetcher=async (url,opts)=>{
    const u=new URL(url)
    const n=+u.searchParams.get('limit')
    assert.equal(u.hostname,okx?'www.okx.com':'fapi.binance.com')
    if (u.pathname.endsWith('/time')) {
      return Response.json(okx ? {code:'0',data:[{ts:now}]} : {serverTime:now})
    }
    assert.equal(u.pathname,okx?'/api/v5/market/trades':'/fapi/v1/trades')
    assert.equal(u.searchParams.get(okx?'instId':'symbol'),okx?'BTC-USDT-SWAP':'BTCUSDT')
    assert.equal(opts.cache,'no-store')
    assert.equal(opts.credentials,'omit')
    assert.equal(opts.redirect,'error')
    assert.ok([1,5].includes(n))
    req.push(n)
    if(n===5) now+=lag
    const data=n===1 ? [first] : more
    if(data instanceof Response) return data
    return Response.json(okx ? {code:'0',data} : data)
  }
  const results=await Promise.all([quote(venue,fetcher),quote(venue,fetcher)])
  assert.deepEqual(req.splice(0),[1,5])
  for(const q of results) assert.deepEqual(withoutClock(q),{venue,price:102,t:base-200,trade_id:22,receivedAt:base})
  assert.deepEqual(priorQuotes(results[0]).map(withoutClock),[
    {venue,price:100,t:base-4300,trade_id:20,receivedAt:base},
    {venue,price:101,t:base-200,trade_id:21,receivedAt:base}])
  assert.deepEqual(priorQuotes(JSON.parse(JSON.stringify(results[0]))),[])
  // A completed request cannot seed another. Even an expired single-row
  // response can be replaced by a verified fresh trade in a same-venue page.
  first=tick(20,base-6001)
  more=[tick(22,base-1,103),tick(21,base-5)]
  const replaced=await quote(venue,fetcher)
  assert.equal(replaced.price,103)
  assert.deepEqual(priorQuotes(replaced).map(t=>t.trade_id),[21])
  assert.deepEqual(req.splice(0),[1,5])
  // Preserve the earlier receipt for overlaps, oldest trade first. A transient
  // adverse trade in the recent page is available separately from the new price.
  first=tick(20,base-4300,101)
  more=[tick(22,base-10),tick(21,base-20,99),first,tick(19,base-4600),tick(18,base-4901)]
  lag=200
  const rebounded=await quote(venue,fetcher)
  assert.equal(rebounded.price,100)
  assert.deepEqual(priorQuotes(rebounded).map(q=>[q.trade_id,q.price,q.receivedAt]),
    [[19,100,base+200],[20,101,base],[21,99,base+200]])
  lag=0
  now=base
  assert.deepEqual(req.splice(0),[1,5])
  first=tick(20,base-2499)
  const primary=await quote(venue,fetcher)
  assert.equal(primary.trade_id,20)
  assert.deepEqual(priorQuotes(primary),[])
  assert.deepEqual(req.splice(0),[1])
  first=tick(20,base-2500)
  const wrong=okx ? {instId:'ETH-USDT-SWAP'} : {symbol:'ETHUSDT'}
  for(const bad of [[],[tick(19,base-2600)],[tick(21,base-2700)],
    [tick(20,base-2500,102)],[tick(21,base-200),tick(21,base-200)],
    [tick(21,base-200),tick(22,base-300)],[tick(21,base+1)],
    [{...tick(22,base-10),...wrong}],[{a:10,p:'99',q:'1',f:3,l:6,T:base-1}],
    new Response('',{status:429}),new Response('',{status:503})]) {
    more=bad
    await assert.rejects(quote(venue,fetcher))
    assert.deepEqual(req.splice(0),[1,5])
  }
  more=[tick(21,base-100)]
  lag=200
  const newer=await quote(venue,fetcher)
  assert.equal(newer.t,base-100)
  assert.equal(newer.receivedAt,base+200)
  assert.deepEqual(req.splice(0),[1,5])
  lag=5001
  await assert.rejects(quote(venue,fetcher),/超时/)
  assert.deepEqual(req.splice(0),[1,5])
  now=base
  for(const status of [403,429,451,503]) {
    let n=0
    await assert.rejects(quote(venue,async()=>{ n++; return new Response('',{status}) }),new RegExp(String(status)))
    assert.equal(n,1)
  }
}

// D1 must not require the older pages or route used for conditional entry.
async function testDirectionMarket(venue, full) {
  const real = client(venue), okx = venue === 'okx'
  const respond = data => Response.json(okx ? {code:'0',data} : data)
  const times = t => respond(okx ? [{ts:t}] : {serverTime:t})
  const fast = async (modify = rows=>rows, changeClock = ()=>null) => {
    const requests = []
    const snap = await directionMarket(venue, async (url,config) => {
      const {pathname,searchParams:p} = new URL(url)
      requests.push(pathname)
      if (pathname.endsWith('/time')) return changeClock(requests.length) || real(url,config)
      assert.equal(pathname,okx ? '/api/v5/market/candles' : '/fapi/v1/klines')
      assert.equal(p.get('limit'),'289')
      assert.equal(p.get(okx?'bar':'interval'),'5m')
      assert.equal(+p.get(okx?'after':'endTime'),okx?bar:bar-1)
      const source = await (await real(url,config)).json()
      const rows = okx ? source.data : source.reverse()  // exchange-native order
      return respond(modify(rows))
    })
    assert.equal(requests.length,3)
    assert.ok(requests[0].endsWith('/time') && requests[2].endsWith('/time'))
    return snap
  }
  // An outage affecting a page older than D1's 289-bar window used to
  // prevent all issuance. Entry still refuses incomplete history.
  const unavailableOlderPage = (url,config) => {
    const params=new URL(url).searchParams
    const end=okx ? +params.get('after') : +params.get('endTime')+1
    if(end>1 && end<=bar-289*step) return new Response('',{status:503})
    return real(url,config)
  }
  await assert.rejects(market(venue,unavailableOlderPage),/503/)
  assert.deepEqual((await directionMarket(venue,unavailableOlderPage)).bars,full.bars.slice(-289))

  const snap=await fast()
  assert.equal(snap.venue,venue)
  assert.equal(snap.asOf,now)
  assert.equal(snap.receivedAt,now)
  assert.deepEqual(snap.bars,full.bars.slice(-289))
  await assert.rejects(fast(rows=>rows.slice(1)),/数量不足/)
  await assert.rejects(fast(rows=>{ rows[17]=rows[16]; return rows }),/缺失、重复或过期/)
  await assert.rejects(fast(rows=>{ rows[0][okx?8:6]=okx?'0':bar; return rows }),/确认收盘/)
  await assert.rejects(fast(rows=>{ rows[1][7]='150'; return rows }),/量价不一致/)
  await assert.rejects(fast(rows=>{
    for(const row of rows) { row[0]-=step; if(!okx) row[6]-=step }
    return rows
  }),/缺失、重复或过期/)
  await assert.rejects(fast(undefined,()=>times(now-2001)),/校时失败/)
  await assert.rejects(fast(undefined,n=>n===3?times(now-1):null),/时间倒退/)
  const initial=now
  now=opened-100
  await assert.rejects(fast(undefined,n=>{
    if(n===3) { now=opened; return times(now) }
  }),/跨越收盘/)
  now=initial
  await assert.rejects(fast(undefined,n=>{
    if(n===3) { now+=1001; return times(initial) }
  }),/缓存过期/)
  now=initial
}

async function testClockSkew() {
  const venue='bn'
  // The phone still thinks the preceding bar is open. Binance already
  // closed the new bar and returned a real trade ahead of device time.
  now=bar-500
  const ahead=client(venue,{skew:1400,at:bar+800})
  const snapshot=await directionMarket(venue,ahead)
  assert.equal(snapshot.bars.at(-1).t,bar)
  const q=await quote(venue,ahead)
  assert.ok(q.t>now)
  assert.equal(q.receivedAt,bar+900)
  assert.equal(q.clock.deviceReceivedAt,bar-500)
  assert.equal(q.clock.serverAt,bar+900)
  assert.equal(exchangeTime(venue,ahead),bar+900)
  assert.equal(exchangeTime('okx',ahead),null)

  const aheadPhone=client(venue,{skew:-1500,at:bar+3000})
  now=bar+4700
  const negative=await quote(venue,aheadPhone)
  assert.equal(negative.receivedAt-negative.t,200)
  assert.equal(negative.clock.serverAt,bar+3200)
  await assert.rejects(quote(venue,client(venue,{at:bar+1000,skew:1400})),/超过五秒/)
  await assert.rejects(quote(venue,client(venue,{skew:2100})),/校时失败/)

  // Disagreement between the held time sample and the subsequent raw page
  // requires another same-venue time check to confirm its newest trade.
  now=bar+8000
  const observed=now+400
  const requests=[]
  const drifting=async url=>{
    const u=new URL(url)
    assert.equal(u.hostname,'fapi.binance.com')
    requests.push(u.pathname)
    if (u.pathname.endsWith('/time')) {
      const recheck=requests.length>1
      return Response.json({serverTime:now+(recheck?500:0)})
    }
    assert.equal(u.pathname,'/fapi/v1/trades')
    assert.equal(u.searchParams.get('symbol'),'BTCUSDT')
    return Response.json([{id:29,price:'49100',qty:'1',time:observed}])
  }
  const verified=await quote(venue,drifting)
  assert.deepEqual(requests,['/fapi/v1/time','/fapi/v1/trades','/fapi/v1/trades','/fapi/v1/time'])
  assert.equal(verified.t,observed)
  assert.equal(verified.receivedAt,now+500)
  assert.equal(verified.clock.tradePageDeviceReceivedAt,now)
  assert.equal(exchangeTime(venue,drifting),now+500)

  // A sleep or wall-clock jump invalidates the earlier projection.
  frozenMonotonic=now
  now+=30000
  assert.equal(exchangeTime(venue,drifting),null)
  frozenMonotonic=undefined
  await assert.rejects(quote(venue,client(venue,{at:now+600,skew:0})),/交易所尚未确认/)
}

try {
  await testClockSkew()
  for (const k of ['okx','bn']) {
    now=bar+4000
    const snap=await market(k,client(k))
    assert.equal(snap.bars.length,1152)
    assert.equal(snap.bars.at(-1).t,bar)
    await testDirectionMarket(k,snap)
    await testFreshQuote(k)
    const q=await quote(k,client(k))
    assert.deepEqual(withoutClock(q),{venue:k,t:now-200,price:100,trade_id:7,receivedAt:now})
    for (const opts of [{at:now-5001},{at:now+1},{wrong:true},{price:NaN}])
      await assert.rejects(quote(k,client(k,opts)))
    assert.equal((await quote(k,client(k,{at:now-5000}))).t,now-5000)
    const p=await planPath(k,plan(),client(k,{noQuote:true}),q)
    assert.equal(p.stopTouched,false)
    assert.equal(p.bar,bar)
    assert.equal((await planPath(k,plan(),client(k,{low:99.8}))).stopTouched,true)
    assert.equal((await planPath(k,plan(-1),client(k,{high:100.2}))).stopTouched,true)
    // Current trade may have moved just beyond the still-changing candle.
    assert.equal((await planPath(k,plan(),client(k,{price:99.7}))).stopTouched,true)
    await assert.rejects(planPath(k,plan(),client(k,{candleT:bar-step})))
    await assert.rejects(planPath(k,plan(),client(k,{at:bar-1})))
    await assert.rejects(planPath(k,plan(),client(k),{...q,venue:'other'}))
    assert.equal((await opening(k,plan(),client(k))).status,'pending_open')
    assert.equal(await settlement(k,opened,client(k)),null)
    now=opened+1000
    await assert.rejects(planPath(k,plan(),client(k)))
    for (const [opts,status] of [
      [{},'entry_confirmed'],[{low:99.8,missing:true},'wait_stop'],
      [{low:99.8,offline:true},'wait_stop'],[{missing:true},'awaiting_open_evidence'],
      [{gap:true},'awaiting_open_evidence'],[{entry:99.8},'open_stop'],[{entry:101},'deviation']
    ]) assert.equal((await opening(k,plan(),client(k,opts))).status,status)
    assert.equal(await settlement(k,opened,client(k,{delay:1001})),null)
    now=opened+3600000
    assert.equal((await opening(k,plan(),client(k))).status,'opening_window_elapsed')
    const due=opened+47
    for (const delay of [0,15000]) {
      const r=await settlement(k,due,client(k,{due,delay}))
      assert.equal(r.t,due+delay)
      assert.equal(r.previous_t,due-1)
      assert.equal(r.trade_id,r.previous_trade_id+1)
      assert.equal(r.receivedAt,now)
    }
    for (const opts of [{delay:15001},{missing:true},{gap:true}])
      assert.equal(await settlement(k,due,client(k,{due,...opts})),null)
    await assert.rejects(settlement(k,due,client(k,{due,wrong:true})))
  }
  const sharedRequests=[]
  const sharedFetch=(url,options)=>{
    const endpoint=new URL(url)
    const venue=endpoint.hostname==='www.okx.com'?'okx':'bn'
    sharedRequests.push([venue,endpoint.pathname.split('/').at(-1)])
    return client(venue)(url,options)
  }
  const joint=await Promise.all(['okx','bn','okx'].map(k=>quote(k,sharedFetch)))
  assert.deepEqual(sharedRequests,[['okx','time'],['bn','time'],['okx','trades'],['bn','trades']])
  assert.deepEqual(joint.map(q=>q.venue),['okx','bn','okx'])
  await assert.rejects(quote('bn',async()=>new Response('',{status:451})),/451/)
  for (const venue of ['okx','bn']) {
    const okx=venue==='okx'
    now=bar+20000
    let page, delay=0, err, latest, requests=[]
    const tick=(id,t=now-100,px=50000)=>okx?
      {instId:'BTC-USDT-SWAP',tradeId:String(id),px:String(px),ts:String(t),sz:'1'}:
      {id,price:String(px),time:t,qty:'1'}
    const get=async (url,opts)=>{
      const u=new URL(url)
      assert.equal(u.hostname,okx?'www.okx.com':'fapi.binance.com')
      assert.equal(opts.cache,'no-store')
      const reply=rows=>Response.json(okx?{code:'0',data:rows}:rows)
      if (u.pathname.endsWith('/time')) {
        requests.push('sync')
        return reply(okx?[{ts:String(now)}]:{serverTime:now})
      }
      assert.equal(u.searchParams.get(okx?'instId':'symbol'),okx?'BTC-USDT-SWAP':'BTCUSDT')
      const n=+u.searchParams.get('limit')
      requests.push(n)
      if (n===1 || n===5) return reply(latest)
      if (err==='timeout') throw new DOMException('timeout','AbortError')
      if (err) return new Response('',{status:err})
      now+=delay
      return reply(page)
    }
    page=[tick(103),tick(100,now-5200),tick(102,now-150,50200),tick(101,now-160)]
    const depth=await quote(venue,get,100)
    assert.equal(depth.trade_id,103)
    assert.deepEqual(priorQuotes(depth).map(q=>[q.trade_id,q.price]),[[101,50000],[102,50200]])
    assert.deepEqual(requests.splice(0),['sync',100])
    // Renew before expiry, not after dropping a valid in-flight price.
    now+=89500
    delay=800
    page=[tick(104)]
    assert.equal((await quote(venue,get,20)).trade_id,104)
    assert.deepEqual(requests.splice(0),['sync',20])
    delay=0
    latest=[tick(105)]
    for(err of [502,503,504,'timeout']) {
      assert.equal((await quote(venue,get,100)).trade_id,105)
      assert.deepEqual(requests.splice(0),[100,1])
    }
    for(err of [403,429,451]) {
      await assert.rejects(quote(venue,get,20),new RegExp(String(err)))
      assert.deepEqual(requests.splice(0),[20])
    }
    err=null
    for(page of [[tick(104),tick(104)],[],[tick(104,now-100),tick(105,now-200)],
      [{...tick(104),...(okx?{instId:'ETH-USDT-SWAP'}:{symbol:'BTCUSDC'})}]]) {
      await assert.rejects(quote(venue,get,100))
      assert.deepEqual(requests.splice(0),[100])
    }
    page=[tick(1,now-4800),tick(2,now-3000)]
    latest=[tick(3),tick(1,now-4800,50001)]
    await assert.rejects(quote(venue,get,20),/不一致/)
    assert.deepEqual(requests.splice(0),[20,5])
    latest=[tick(3),tick(2,now-3000),tick(1,now-4800)]
    const recovered=await quote(venue,get,20)
    assert.deepEqual(priorQuotes(recovered).map(q=>q.trade_id),[1,2])
    assert.deepEqual(requests.splice(0),[20,5])
    page=latest=[tick(4,now-5001)]
    await assert.rejects(quote(venue,get,100),/五秒/)
    assert.deepEqual(requests.splice(0),[100,5])
    await assert.rejects(quote(venue,get,2000),/深度/)
  }
  console.log('PASS bounded foreground pages, fresh intermediate stops, pre-expiry resync, transient fallback and denial isolation')
  console.log('PASS both venue clocks, 289/1152 closed snapshots, single-flight and rechecked fresh trades, wait path, opening precedence, adjacent-trade settlement')
} finally {
  Date.now=original
  Object.defineProperty(globalThis,'performance',originalPerformance)
}
