import assert from 'node:assert/strict'
import {readFileSync as read} from 'node:fs'
import {resolve} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'

const dist=resolve(process.argv[2])
const {notebook,sheet}=await import(dist+'/paper.mjs')
const {result,summarize}=await import(dist+'/direction.mjs')
const {attach}=await import(dist+'/view.mjs')
const html=read(dist+'/index.html','utf8')
const models=JSON.parse(read(dist+'/models.json'))
const hash=html.match(/data-hash="([a-f0-9]{64})"/)[1]
const F=300000,H=12*F,T=models.bn.start+H
const map=new Map()
const storage={
  setItem:(k,s)=>map.set(k,s),getItem:k=>map.get(k)??null,
  get length(){return map.size},key:j=>[...map.keys()][j]
}
let on=true,now=T+1000
const base={hash,models,storage,visible:()=>on,lock:(_,fn)=>fn(),tilt:(bank,d)=>({side:d.sign}),
  now:()=>now,clock:async()=>now}
function input(log,t,delay,sign=1,k='bn',bars=[]){
  const m=models[k]
  const q={side:0,end:t,close:90,cut:m.cut,long:.0001,short:0}
  log.observe(m,{sign,trade:{t:t+delay},bars,end:t},q,t+delay,{venue:k})
}
const log=notebook(base)
input(log,T,-1)
input(log,T,F)
on=false
input(log,T,1000)
assert.equal(log.list('bn').length,0)
on=true
input(log,T,F-1)
input(log,T,F-1,-1)
assert.equal(log.list('bn').length,1)
assert.equal(log.get('bn',T).side,1)
input(log,T+F,100,-1)
input(log,T+F,900,-1,'okx')
assert.equal(log.list('okx').length,1)
assert.equal(log.list('bn').length,2)
assert.equal(log.get('bn',T).rule,'below')
const fresh=notebook(base)
assert.deepEqual(fresh.list('bn'),log.list('bn'))
assert.equal(notebook({...base,hash:'new'}).list('bn').length,0)
const bars=Array.from({length:13},(_,j)=>[T+j*F,100+j,120,90,110])
input(fresh,T+H,3000,-1,'bn',bars.slice(1,12))
assert(!fresh.get('bn',T).finish)
input(fresh,T+H,4000,-1,'bn',bars.slice(0,12))
const r=fresh.get('bn',T)
assert.equal(r.entry,101)
assert.equal(r.finish,110)
assert.equal(result(r).correct,true)
assert.equal(result(r).net,(10000*(110*.9998-101*1.0002)-5*(110*.9998+101*1.0002))/101)
assert.equal(summarize(fresh.list('bn')).pending,2)
const back=notebook({...base,readPage:async()=>bars.slice(1)})
now=T+H+F-1
await back.retry('bn',true)
assert(!back.get('bn',T+F).finish)
now++
await back.retry('bn',true)
assert.equal(result(back.get('bn',T+F)).correct,false)
assert.deepEqual(back.get('bn',T),r)
assert.equal(result({...r,entry:110}).correct,false)
assert.equal(result({...r,side:0}),null)
assert.equal(sheet('bn',back.list('bn'),'observed').trim().split('\n').length,4)
assert([...map.keys()].every(k=>k.startsWith('v19.d1.')))
assert(!back.problem('bn'))
console.log('PASS initial lock, foreground, clock boundaries, duplicate, gap, price, cost, reopen and CSV')
if(process.argv.includes('--public')){
  // Exercise the complete controller with ephemeral storage and actual public endpoints.
  const real=globalThis.fetch
  globalThis.fetch=async (url,opts)=>{
    if(!url.startsWith('https:'))return new Response(read(dist+'/'+url))
    assert.match(url,/^https:\/\/(www\.okx\.com\/api\/v5\/(public|market)\/|fapi\.binance\.com\/fapi\/v[12]\/)/)
    assert.equal(opts.credentials,'omit')
    return real(url,{...opts,headers:{Origin:'https://example.org'}})
  }
  map.clear()
  const ids=[...html.matchAll(/\sid="([^"]+)"/g)].map(m=>m[1])
  assert.equal(new Set(ids).size,ids.length)
  const elements=Object.fromEntries(ids.map(id=>[id,{dataset:{},textContent:'',setAttribute(k,v){this[k]=v},classList:{toggle(k,v){this[k]=v}}}]))
  elements.app.dataset={hash,models:JSON.stringify(models),stats:html.match(/data-stats='([^']+)'/)[1]}
  const events={}
  const doc={getElementById:id=>elements[id],hidden:false,addEventListener:(k,fn)=>{events[k]=fn}}
  const win={localStorage:storage,navigator:{},addEventListener:doc.addEventListener,setInterval(fn){events.interval=fn}}
  attach(doc,win)
  const txt=id=>elements[id].textContent
  for(const k of ['okx','bn']){
    if(k==='bn'){elements.bn.onclick();assert.equal(txt('lean'),'核验中')}
    for(let j=0;j<160;j++){
      await sleep(180)
      events.interval()
      if(/288 次/.test(txt('testSource'))&&elements.app.dataset.mode==='ready')break
      if(/历史数据未核验/.test(txt('testSource'))||elements.app.dataset.mode==='error')break
    }
    console.log(k,...['call','lean','testTime','testSource','testRight','testNet','lastDone'].map(txt))
    assert.equal(elements.app.dataset.mode,'ready',txt('why'))
    assert(['偏涨','偏跌','持平'].includes(txt('lean')))
    assert.match(txt('testSource'),/288 次/)
    assert.match(txt('paperMean'),/USDT/)
    elements.hoursOnly.onclick();assert.match(txt('testSource'),/24 次/)
    elements.hoursOnly.onclick()
    // A test spanning a new 5-minute close can collect a second observation.
    const observed=JSON.parse(storage.getItem('v19.d1.'+hash+'.'+k))
    assert(observed.length>0 && observed.every(r=>!r[8]&&r[1]>=r[0]&&r[1]<r[0]+F))
    assert.equal(new Set(observed.map(r=>r[0])).size,observed.length)
    elements.localTab.onclick();assert(txt('testSource').endsWith(observed.length+' 次待核对'))
    elements.recentTab.onclick()
    assert.equal(txt('testPage'),'1 / 29')
    elements.nextTests.onclick();assert.equal(txt('testPage'),'2 / 29')
    elements.prevTests.onclick()
  }
  doc.hidden=true;events.visibilitychange()
  assert.equal(txt('lean'),'暂停')
  console.log('PASS both markets, 24h replay, hourly subset, locked direction, pagination and suspension')
}
