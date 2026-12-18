// Offline regression cases by default. --public checks only unauthenticated exchange endpoints.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {resolve} from 'node:path'
import {createHash} from 'node:crypto'
import {setTimeout as sleep} from 'node:timers/promises'

const root=resolve(process.argv[2])
const read=p=>readFileSync(root+'/'+p)
const {feed,loadBank,cooldown,explain,fresh,WINDOW}=await import(root+'/live.mjs')
const {draw,attach}=await import(root+'/view.mjs')
const {snapshot}=await import(root+'/v18/market.mjs')
const {decide}=await import(root+'/onset.mjs')
const html=read('index.html').toString()
const hash=html.match(/data-hash="([a-f0-9]{64})"/)[1]
assert.equal(hash,createHash('sha256').update(read('models.json')).digest('hex'))
const stats=JSON.parse(html.match(/data-stats='([^']+)'/)[1])
assert(!html.includes('@@'))
assert(html.includes('href="brief.html"')&&read('brief.html').toString().includes('href="./"'))
const originalFetch=globalThis.fetch
const localFetch=async p=>{
  assert(['models.json','v18/bn.json','v18/okx.json'].includes(p))
  return new Response(read(p))
}
globalThis.fetch=localFetch
const load=k=>loadBank(k,hash)
for(const k of ['bn','okx']){
  const m=await load(k)
  assert.equal(m.bank.venue,k)
  await assert.rejects(loadBank(k,'0'.repeat(64)),/校验/)
  const a=stats[k][0],b=stats[k][1],c=stats[k][-1]
  for(const key of ['n','wins','right']) assert.equal(a[key],b[key]+c[key])
}
assert.deepEqual(stats.bn[0],{n:569,right:284,wins:231})
assert.deepEqual(stats.okx[0],{n:558,right:272,wins:225})
const F=300000,T=1797595200000
const data=(end=T,t=end+1000)=>({
  end,delta:0,trade:{t,price:50101},
  bars:Array.from({length:13},(_,i)=>[end-(13-i)*F,0,0,0,50000+i])
})
const q={long:.31,short:.02,side:1,end:T,cut:.15}
assert.equal(explain(q,0,T+WINDOW-1).side,1)
assert.equal(explain(q,0,T+WINDOW).side,0)
assert.match(explain({...q,cooldown:true,side:0},T-F,T+1000).why,/冷却/)
assert.match(explain({...q,long:.02,side:0},0,T+1000).why,/一样强/)
assert.match(explain({...q,long:.01,side:0},0,T+1000).why,/门槛/)
assert.equal(fresh(data(),T+12999),true)
assert.equal(fresh(data(),T+13000),false)
assert.equal(fresh(data(T,T+1700),T),false)
assert.equal(fresh(data(T,T+F),T+F),false)
const unavailable=cooldown({getItem(){throw Error()},setItem(){throw Error()}})
unavailable.save('t',T)
assert.equal(unavailable.read('t'),T)
assert(unavailable.temporary)
assert.throws(()=>cooldown({getItem:()=>'-1'}).read('t'),/冷却/)
let now=T+1000,saves=0
const logs=new Map()
const storage={getItem:key=>logs.get(key)??null,setItem:(key,v)=>{saves++;logs.set(key,v)}}
let item=data(),cause='',quote=50102
const make=(options={})=>feed({
  now:()=>now,book:cooldown(storage),load:async k=>({bank:{venue:k},settings:{kind:'V19-W08',start:T-F}}),
  scan:async()=>{if(cause)throw Error(cause);return item},
  judge:(bank,m,d,last)=>({...q,end:d.end,cooldown:last>0&&last<d.end&&d.end-last<=6*F,
    side:bank.venue==='bn'?-1:1}),
  read:async k=>{assert.equal(k,'okx');return [{instId:'BTC-USDT-SWAP',instType:'SWAP',ts:now,last:quote}]},
  ...options
})
const monitor=make()
monitor.resume()
await monitor.refresh('okx')
assert.equal(monitor.state('okx').side,1)
assert.equal(saves,1)
now+=6500
await monitor.refresh('okx')
assert.equal(monitor.state('okx').trade.price,quote)
assert.equal(saves,1)
now=T+WINDOW-1
assert.equal(monitor.state('okx').mode,'pending')
item=data(T,now)
await monitor.refresh('okx')
assert.equal(saves,1)
assert.equal(monitor.state('okx').left,1)
now++
assert.equal(monitor.state('okx').side,0)
assert.match(monitor.state('okx').why,/90 秒/)
monitor.invalidate('bn')
await monitor.refresh('bn')
assert.equal(monitor.state('bn').side,0)
assert.equal(saves,1)
for(const n of [1,6,7]){
  now=T+n*F+3000
  item=data(T+n*F,now)
  await monitor.refresh('okx')
  assert.equal(monitor.state('okx').side,n<=6?0:1)
}
assert.equal(saves,2)
monitor.pause()
assert.equal(monitor.state('okx').mode,'off')
monitor.resume()
assert.equal(monitor.state('okx').mode,'pending')
await monitor.refresh('bn')
assert.equal(monitor.state('bn').side,-1)
for(cause of ['HTTP 451','HTTP 429','最新成交报价已过期','模型超出有效期','量价核验失败','连接异常']){
  monitor.invalidate('okx')
  await monitor.refresh('okx')
  const x=monitor.state('okx')
  assert.equal(x.mode,'error')
  assert.equal(x.side,undefined)
  assert.equal(x.trade,undefined)
  assert(x.retry>=15)
}
cause=''
now+=61000
item=data(T+7*F,now)
await monitor.refresh('okx')
assert.equal(monitor.state('okx').mode,'ready')
for(const action of ['pause','invalidate']){
  let release
  const slow=make({scan:()=>new Promise(ok=>{release=ok})})
  slow.resume()
  const before=saves
  const job=slow.refresh('bn')
  await sleep(1)
  slow[action]('bn')
  release(item)
  await job
  assert.equal(saves,before)
  assert(!slow.state('bn').trade)
}
console.log('PASS parameter and market checks, quote age, window, cooldown, retry and race guards')
const ids=[...html.matchAll(/\sid="([^"]+)"/g)].map(m=>m[1])
assert.equal(new Set(ids).size,ids.length)
const elements=Object.fromEntries(ids.map(id=>[id,{
  dataset:{},textContent:'',setAttribute(k,v){this[k]=v},classList:{toggle(k,v){this[k]=v}}
}]))
elements.app.dataset={stats:JSON.stringify(stats),hash,models:html.match(/data-models='([^']+)'/)[1]}
const events={}
const doc={getElementById:id=>elements[id],hidden:false,addEventListener:(k,fn)=>{events[k]=fn}}
const win={localStorage:storage,navigator:{},addEventListener:doc.addEventListener,setInterval(fn){events.interval=fn}}
for(const k of ['bn','okx']){
  for(const side of [-1,0,1]){
    const x={...data(),mode:'ready',side,why:'test',left:89,label:side===1?'看多':side===-1?'看空':'观望'}
    draw(doc,k,x,stats)
    assert([elements.long,elements.short,elements.wait].filter(e=>e.classList.active).length===1)
    const r=stats[k][side]
    assert.equal(elements.correctN.textContent,r.right+' / '+r.n+' 次')
    assert.equal(elements.winsN.textContent,r.wins+' / '+r.n+' 次')
    assert.equal(elements.right.textContent,(100*r.right/r.n).toFixed(1)+'%')
    assert.match(elements.timer.textContent,/1:29/)
    assert(!elements.trend.hidden&&!elements.line.d.includes('NaN'))
    draw(doc,k,{mode:'error',why:'fail',retry:15},stats)
    assert(elements.trend.hidden&&elements.price.textContent==='—')
    assert(![elements.long,elements.short,elements.wait].some(e=>e.classList.active))
    assert.equal(elements.call.textContent,'暂停判断')
  }
}
globalThis.fetch=async p=>p.startsWith('https:')?new Response('',{status:451}):localFetch(p)
attach(doc,win)
await sleep(50)
assert.equal(elements.app.dataset.mode,'error')
assert.match(elements.why.textContent,/OKX/)
elements.bn.onclick()
assert.equal(elements.price.textContent,'—')
await sleep(40)
assert.match(elements.why.textContent,/币安/)
assert.equal(elements.correctN.textContent,'284 / 569 次')
doc.hidden=true;events.visibilitychange()
assert.equal(elements.app.dataset.mode,'off')
doc.hidden=false;events.visibilitychange()
assert.equal(elements.app.dataset.mode,'pending')
win.navigator.onLine=false
events.offline()
assert.match(elements.why.textContent,/网络已断开/)
win.navigator.onLine=true
events.online()
assert.equal(elements.app.dataset.mode,'pending')
events.pagehide()
assert.equal(elements.app.dataset.mode,'off')
console.log('PASS 6 history groups, direction labels, DOM controls, venue switch and page lifecycle')
if(process.argv.includes('--public')){
  globalThis.fetch=async (url,opts)=>{
    if(!url.startsWith('https:'))return localFetch(url)
    assert.match(url,/^https:\/\/(www\.okx\.com\/api\/v5\/(public|market)\/|fapi\.binance\.com\/fapi\/v[12]\/)/)
    assert.equal(opts.credentials,'omit')
    return originalFetch(url,{...opts,headers:{Origin:'https://example.org'}})
  }
  const {tracker}=await import(root+'/forward.mjs')
  const journal=tracker({hash,models:JSON.parse(elements.app.dataset.models)})
  const live=feed({load,book:cooldown(null),inspect:journal.inspect,scan:async m=>{
    const d=await snapshot(m)
    assert.equal(d.bars.length,289)
    return d
  },judge:(...args)=>{
    const q=decide(...args)
    assert(q.close>0&&Number.isFinite(q.long+q.short))
    return q
  }})
  live.resume()
  await Promise.all(['bn','okx'].map(async k=>{
    await live.refresh(k)
    const x=live.state(k)
    console.log(k,x.mode,x.end&&new Date(x.end).toISOString(),x.label,x.why)
    if(x.mode!=='ready'){process.exitCode=1;return}
    draw(doc,k,x,stats)
    assert.equal(elements.app.dataset.mode,'ready')
    assert.notEqual(elements.price.textContent,'—')
    await sleep(6200)
    await live.refresh(k)
    const updated=live.state(k)
    assert.equal(updated.mode,'ready',updated.why)
    console.log(k,'quote refreshed',new Date(updated.trade.t).toISOString(),'timely checks',journal.coverage(k).n)
    assert.equal(journal.list(k).length,Number(x.side!==0))
  }))
}
