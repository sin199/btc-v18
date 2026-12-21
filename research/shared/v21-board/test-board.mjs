// Render the actual controller with an in-memory DOM contract and frozen public API responses.
// Exercises event wiring and generated SVG coordinates, not browser layout or CORS.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {simulate} from './public/paper.mjs'
import {aggregate, date} from './public/plot.mjs'
import {LEDGER_KEY} from './public/ledger.mjs'

const read=file=>JSON.parse(readFileSync(new URL('./public/'+file,import.meta.url)))
const feed=read('snapshot.json'),archive=read('history.json')
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,`${a} vs ${b}`)

test('Archive portfolio and simulated stop paths',()=>{
  assert.equal(archive.length,338)
  const shorts=archive.filter(t=>t.venue==='bn'&&t.side===-1)
  for(const [flag,n,c,target] of [['s000',58,'early',43.53117008338],
      ['s000',58,'wait',26.2414848506],['s000',58,'late',31.28674972026],
      ['s110',52,'late',23.90068791443],['s111',66,'late',28.61516679348]]){
    const rows=shorts.filter(t=>t[flag])
    assert.equal(rows.length,n)
    near(rows.reduce((s,t)=>s+simulate(t,c,'base').netBp,0)/n,target)
  }
  for(const trade of archive){
    for(const clock of ['early','wait','late']){
      for(const mode of ['base','fixed','trail']){
        const r=simulate(trade,clock,mode)
        assert.ok(Number.isFinite(r.netBp)&&r.exitTime>=r.entryTime)
        assert.equal(r.entry,trade[clock].entry)
        if(r.reason==='expiry')near(r.netBp,trade[clock].funded)
        for(let j=1;j<r.stops.length;j++){
          assert.ok((r.stops[j][1]-r.stops[j-1][1])*trade.side>=0)
        }
      }
    }
  }
})

test('Closed bars align to the interval. Beijing date rolls over at 16 UTC.',()=>{
  assert.equal(date(Date.UTC(2026,11,31,16,5),'all'),'2027-01-01 00:05')
  for(const size of [1,3,12]){
    const candles=aggregate(feed.bn.recent,size)
    for(const r of candles){
      assert.equal(r[0]%(size*300000),0)
      assert.ok(r[0]+size*300000<=feed.asOf)
    }
  }
})

test('Controller renders all views, changes clock, handles disconnects and recovers',async t=>{
  let blocked=true
  let liveFeed=feed
  const ui={},events={}
  const storage=new Map()
  function get(id){
    return ui[id]??={id,clientWidth:770,clientHeight:340,style:{},querySelector:get,
      setAttribute(){},close(){this.open=false},showModal(){this.open=true}}
  }
  const check=()=>{
    assert.doesNotMatch(ui.app.innerHTML,/NaN|undefined|Infinity/)
    assert.doesNotMatch(ui.chart.innerHTML,/NaN|undefined|Infinity/)
  }
  globalThis.window={addEventListener(){},localStorage:{
    getItem:key=>storage.get(key)??null,
    setItem:(key,value)=>storage.set(key,value)
  }}
  globalThis.document={hidden:false,getElementById:get,querySelectorAll:()=>[],
    addEventListener:(name,cb)=>{events[name]=cb}}
  globalThis.location={hash:'#live'}
  globalThis.scrollTo=()=>{}
  t.mock.method(globalThis,'setInterval',cb=>{events.poll=cb})
  t.mock.method(Date,'now',()=>liveFeed.asOf)
  t.mock.method(globalThis,'fetch',async url=>{
    if(url.startsWith('./'))return Response.json(url.includes('snapshot')?feed:archive)
    if(blocked)throw new Error('offline')
    const u=new URL(url),bn=u.hostname.includes('binance'),m=liveFeed[bn?'bn':'by']
    const wrap=list=>({time:liveFeed.asOf,retCode:0,result:{category:'linear',symbol:'BTCUSDT',list}})
    if(u.pathname.endsWith('/time'))return Response.json({time:liveFeed.asOf,serverTime:liveFeed.asOf,retCode:0})
    if(url.includes('ticker')){
      const tick={symbol:'BTCUSDT',lastPrice:m.price,priceChangePercent:m.dayChange,
        price24hPcnt:m.dayChange/100,closeTime:liveFeed.asOf}
      return Response.json(bn?tick:wrap([tick]))
    }
    if(url.includes('funding')){
      const list=m.rates.map(([ms,fundingRate])=>({symbol:'BTCUSDT',fundingTime:ms,fundingRateTimestamp:ms,fundingRate}))
      return Response.json(bn?list:wrap(list))
    }
    const four=u.searchParams.get('limit')==='999'
    const candles=four?m.bars:m.recent
    return Response.json(bn?candles.map(r=>[...r,r[0]+(four?14400000:300000)-1]):wrap(candles))
  })
  const nav=hash=>{location.hash=hash;window.onhashchange()}
  const click=(action,value)=>events.click({target:{closest:()=>({dataset:{action,value}})}})
  const select=(choice,value)=>events.change({target:{dataset:{choice},value}})
  await import('./public/app.mjs')
  await new Promise(r=>setImmediate(r))
  assert.match(ui.app.innerHTML,/已暂停/)
  assert.match(ui.alert.textContent,/快照/)
  assert.match(ui.app.innerHTML,/上次判断为/)
  assert.match(ui.app.innerHTML,/双所快照时间/)
  assert.equal(storage.has(LEDGER_KEY),false,'offline snapshot cannot write the paper ledger')
  assert.match(ui.chart.innerHTML,/polyline/)
  check()
  blocked=false
  await ui.refresh.onclick()
  assert.equal(ui.health.className,'ok',ui.alert.textContent)
  assert.match(ui.app.innerHTML,/124<\/b>/)
  click('filter','-1')
  assert.match(ui.app.innerHTML,/46.6%/)
  click('venue','by')
  click('interval','240')
  click('expand')
  assert.equal(ui.full.open,true)
  ui.close.onclick()
  ui.chart.clientWidth=305
  nav('#replay')
  for(const key of ['original','wait','late','rescan','all']){
    select('rule',key)
    for(const mode of ['base','fixed','trail']){
      select('mode',mode)
      click('step','1')
      check()
      assert.match(ui.app.innerHTML,/模拟成交/)
    }
  }
  click('page','1')
  nav('#model')
  assert.match(ui.app.innerHTML,/ADX 14/)
  nav('#live')
  blocked=true
  await ui.refresh.onclick()
  assert.match(ui.app.innerHTML,/已暂停/)
  assert.equal(ui.alert.hidden,false)
  check()

  // A real signal must be registered before pricing its T+5 entry. At the
  // next decision the open card changes, yet the previous fill must settle.
  const five=300_000,four=14_400_000,slot=2*four
  const start=(Math.ceil(feed.asOf/(3*slot))*3+2)*slot
  function market(asOf){
    const candle=(t,price)=>[t,price,price+1,price-1,price,100]
    const bars=Array.from({length:999},(_,i)=>{
      const t=Math.floor(asOf/four)*four+(i-999)*four
      return candle(t,2000+Math.max(0,51+(t-start)/four))
    })
    const recent=Array.from({length:576},(_,i)=>candle(Math.floor(asOf/five)*five+(i-576)*five,2050))
    const rates=Array.from({length:199},(_,i)=>{
      const t=Math.floor(asOf/slot)*slot+(i-198)*slot
      return [t,-(200+(t-start)/slot)*1e-7]
    })
    return {bars,recent,rates,price:2050,dayChange:0}
  }
  async function advance(asOf){
    const m=market(asOf)
    liveFeed={asOf,bn:m,by:m}
    await ui.refresh.onclick()
  }
  const booked=()=>JSON.parse(storage.get(LEDGER_KEY)).decisions.find(r=>r.t===start)
  blocked=false
  await advance(start+60_000)
  assert.equal(booked().kind,'fresh')
  assert.match(ui.app.innerHTML,/待核入场/)
  await advance(start+2*five)
  assert.equal(booked().venues.bn.status,'open')
  assert.match(ui.app.innerHTML,/持仓中/)
  await advance(start+slot+five)
  assert.equal(booked().venues.bn.status,'closed')
  assert.equal(booked().venues.by.exitTime,start+slot)
  assert.match(ui.app.innerHTML,/已结算/)
  assert.match(ui.app.innerHTML,/观望/)
  check()
})
