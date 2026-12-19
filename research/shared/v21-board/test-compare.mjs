import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {summarize,validateLegacy,netMark,five,live21} from './public/four.mjs'
import {makeServer} from './server.mjs'
const read=key=>JSON.parse(readFileSync(new URL('./public/'+key+'.json',import.meta.url)))
const book=read('legacy-snapshot'),rows=read('compare')
const feed=read('snapshot')
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-7,a+' vs '+b)

test('Four independent series, both fixed expiries, filters and equal notional',()=>{
  for(const m of [30,60]){
    const stats=summarize(rows,m,0,1000)
    assert.deepEqual(stats.map(s=>s.n),[993,7,831,11])
    assert.deepEqual(stats.map(s=>s.long),[378,3,343,0])
    assert.deepEqual(stats.map(s=>s.win),m===30?[266,2,217,3]:[330,3,260,2])
    assert.deepEqual(stats.map(s=>s.right),m===30?[540,2,438,5]:[514,3,433,5])
    assert.deepEqual(stats.map(s=>+s.total.toFixed(2)),m===30?[-1294,-18.65,-1156.33,-18.05]:[-1354.66,-26.16,-1182.81,-23])
    const l=summarize(rows,m,1,500), s=summarize(rows,m,-1,500)
    assert.equal(l[3].mean,null)
    assert.equal(l[3].total,null)
    stats.forEach((v,i)=>{
      near(2*((l[i].total??0)+s[i].total),v.total)
      near(v.gross+v.funding-v.fees,v.net)
    })
    for(const r of rows){
      const x=r['m'+m]
      near(netMark(r.entry,x.exit,r.side)+x.funding,x.net)
    }
  }
  assert.throws(()=>summarize(rows,29,0,1000))
  assert.equal(netMark(null,123,1),null)
  assert.equal(live21(null,null),null)
})

test('Reject late or mismatched decisions and premature simulated entries',()=>{
  const time=book.asOf, t=time-time%five
  assert.equal(validateLegacy(book,time),book)
  const wrong={...book,asOf:t+five-1}
  assert.throws(()=>validateLegacy(wrong,t+five))
  assert.throws(()=>validateLegacy(book,time+31000))
  const clone=structuredClone(book)
  Object.assign(clone.models[0],{side:1,signalTime:t-five,entryTime:t,entry:40000})
  assert.throws(()=>validateLegacy(clone,time))
  clone.models[0].entry=null
  assert.equal(validateLegacy(clone,time),clone)
  clone.models[2].t-=five
  assert.throws(()=>validateLegacy(clone,time))
})

test('Independent market caches and read-only fallback with no stale data',async()=>{
  let now=book.asOf,calls=0
  const server=makeServer({},async()=>feed,()=>now,async()=>{calls++;return book})
  const url='https://example.org/api/legacy'
  const query=()=>server.fetch(new Request(url))
  const [a,b]=await Promise.all([query(),query()])
  assert.equal(a.status,200)
  assert.deepEqual(await b.json(),book)
  assert.equal(calls,1)
  assert.equal((await server.fetch(new Request(url,{method:'POST'}))).status,405)
  now+=31000
  assert.equal((await query()).status,503)
})

test('Dashboard at phone width, compare navigation, offline history and live recovery',async t=>{
  const listeners={},ui={},requests=[]
  const get=id=>ui[id]??={id,clientWidth:295,clientHeight:275,style:{},querySelector:get,
    setAttribute(){},showModal(){this.open=true},close(){this.open=false},scrollIntoView(){}}
  get('source').href='https://example.org/source'
  globalThis.window={addEventListener(){}}
  globalThis.document={hidden:false,getElementById:get,querySelectorAll:()=>[],
    addEventListener:(name,cb)=>(listeners[name]??=[]).push(cb)}
  globalThis.location={hash:''}
  globalThis.scrollTo=()=>{}
  let online=false,clock=book.asOf
  t.mock.method(Date,'now',()=>clock)
  t.mock.method(globalThis,'setInterval',cb=>{listeners.poll=cb})
  t.mock.method(globalThis,'fetch',async url=>{
    requests.push(url)
    if(url.endsWith('.json'))return Response.json(read(url.slice(2,-5)))
    if(online&&url==='./api/legacy')return Response.json(book)
    if(online&&url==='./api/market')return Response.json(feed)
    throw Error('offline')
  })
  const click=(four,arg)=>listeners.click.forEach(fn=>fn({target:{
    closest:key=>key==='[data-four]'?{dataset:{four,arg:String(arg)}}:null}}))
  const check=()=>{
    assert.doesNotMatch(ui.app.innerHTML+' '+ui['four-live'].innerHTML,/NaN|undefined|Infinity/)
    assert.doesNotMatch(ui.chart.innerHTML,/NaN|undefined|Infinity/)
  }
  const ready=()=>new Promise(resolve=>setImmediate(resolve))
  await import('./public/app.mjs')
  await ready()
  await ui.refresh.onclick()
  assert.match(ui.app.innerHTML,/V17.1/)
  assert.match(ui.app.innerHTML,/\+0.0096%/)
  assert.match(ui.app.innerHTML,/-0.1400%/)
  assert.match(ui.app.innerHTML,/-1,294.00/)
  assert.match(ui['four-live'].innerHTML,/快照/)
  assert.match(ui.chart.innerHTML,/>出</)
  assert.equal(requests.includes('./history.json'),false)
  click('minutes',60)
  assert.match(ui.app.innerHTML,/-1,354.66/)
  click('model','V21')
  click('side',1)
  assert.match(ui.app.innerHTML,/没有开仓记录/)
  click('side',-1)
  click('step',1)
  assert.match(ui.app.innerHTML,/2 \/ 11/)
  click('page',1)
  assert.match(ui.app.innerHTML,/9 \/ 11/)
  click('pick',10)
  assert.match(ui.app.innerHTML,/11 \/ 11/)
  for(const v of ['V15','V16','V17','V21']){
    click('model',v)
    for(const m of [30,60]){click('minutes',m);check()}
  }
  click('side',0)
  listeners.change.forEach(fn=>fn({target:{id:'size',value:'500',dataset:{}}}))
  assert.match(ui.app.innerHTML,/-11.50/)
  online=true
  await ui.refresh.onclick()
  assert.match(ui.health.textContent,/4\/4 在线/)
  clock+=95000
  online=false
  listeners.poll()
  await ready()
  await ui.refresh.onclick()
  assert.match(ui.health.textContent,/监测暂停/)
  for(const hash of ['#replay','#live','#model','#compare']){
    location.hash=hash; window.onhashchange()
    await ready()
    check()
  }
  assert.equal(requests.filter(u=>u==='./history.json').length,1)
  assert.match(ui.app.innerHTML,/V21 回放/)
})
