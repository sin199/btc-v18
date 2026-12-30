// Node-only synthetic exchange responses. No real network, model or signal records.
import assert from 'node:assert/strict'
import {market, directionMarket, opening, planPath, quote, settlement} from './live/market.mjs'

const step = 300000, bar = 1798528500000, opened = bar + step
const original = Date.now
let now
Date.now = () => now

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
    if (pathname.endsWith('/time')) return json(okx?[{ts:now}]:{serverTime:now})
    assert.equal(p.get(okx?'instId':'symbol'),okx?'BTC-USDT-SWAP':'BTCUSDT')
    const limit=+p.get('limit')
    if(pathname.endsWith('/trades')&&limit===1) {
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

try {
  for (const k of ['okx','bn']) {
    now=bar+4000
    const snap=await market(k,client(k))
    assert.equal(snap.bars.length,1152)
    assert.equal(snap.bars.at(-1).t,bar)
    await testDirectionMarket(k,snap)
    const q=await quote(k,client(k))
    assert.deepEqual(q,{venue:k,t:now-200,price:100,trade_id:7,receivedAt:now})
    for (const opts of [{at:now-5001},{at:now+1},{wrong:true},{price:NaN}])
      await assert.rejects(quote(k,client(k,opts)))
    assert.equal((await quote(k,client(k,{at:now-5000}))).t,now-5000)
    const p=await planPath(k,plan(),client(k,{noQuote:true}),q)
    assert.equal(p.stopTouched,false)
    assert.equal(p.bar,bar)
    const c1=side=>({version:'V23-C1',venue:k,t:bar,side,plan:plan(side),initial:q,limitBp:15})
    assert.equal((await planPath(k,c1(1),client(k),q)).guardTouched,false)
    for(const side of [1,-1]) {
      const opts=side===1?{low:99.85}:{high:100.15}
      const veto=await planPath(k,c1(side),client(k,opts),q)
      assert.equal(veto.stopTouched,false)
      assert.equal(veto.guardTouched,true)
      await assert.rejects(planPath(k,{...c1(side),limitBp:1},client(k),q))
      await assert.rejects(planPath(k,{...c1(side),initial:{...q,venue:'wrong'}},client(k),q))
    }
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
    for(const side of [1,-1]) {
      const opts=side===1?{low:99.85}:{high:100.15}
      assert.equal((await opening(k,c1(side),client(k))).status,'awaiting_open_evidence')
      assert.equal((await opening(k,c1(side),client(k,{candleT:opened}))).status,'entry_confirmed')
      assert.equal((await opening(k,c1(side),client(k,{candleT:opened,entry:100.05}))).status,'opening_mismatch')
      assert.equal((await opening(k,c1(side),client(k,{...opts,offline:true}))).status,'guard_touch')
      assert.equal((await opening(k,plan(side),client(k,opts))).status,'entry_confirmed')
    }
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
  await assert.rejects(quote('bn',async()=>new Response('',{status:451})),/451/)
  let retries=0
  const checkBlocked=async()=>{retries++;throw Error('unexpected network retry')}
  await assert.rejects(quote('bn',checkBlocked),/451/)
  await assert.rejects(market('bn',checkBlocked),/451/)
  await assert.rejects(settlement('bn',opened,checkBlocked),/451/)
  await assert.rejects(quote('okx',async()=>new Response('',{status:429,headers:{'Retry-After':'120'}})),/限流/)
  now+=61000
  await assert.rejects(quote('okx',checkBlocked),/限流/)
  now+=60000
  assert.equal((await quote('okx',client('okx'))).price,100)
  await assert.rejects(quote('okx',async()=>new Response('',{status:403})),/403/)
  await assert.rejects(directionMarket('okx',checkBlocked),/403/)
  assert.equal(retries,0)
  console.log('PASS venue restrictions stop all subsequent requests, rate limits apply across feeds')
  console.log('PASS both venue clocks, 289/1152 closed snapshots, fresh trades, wait path, opening precedence, adjacent-trade settlement')
} finally {
  Date.now=original
}
