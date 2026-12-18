// Node-only fixtures. Never write into a Site visitor's storage.
import assert from 'node:assert/strict'
import {resolve} from 'node:path'
import {readFileSync} from 'node:fs'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
import {setTimeout as sleep} from 'node:timers/promises'
const dist=resolve(process.argv[2])
const {Journal,judgement,stats,csv,HORIZON,WINDOW,candles,resolveBars,exchangeNow,prefix}=
 await import(dist+'/journal.mjs')
const {tracking}=await import(dist+'/tracking.mjs')
const settings=JSON.parse(readFileSync(dist+'/models.json'))
const F=300000,end=settings.bn.start+24*F
const quote=(k,side=1,time=end)=>({side,close:101,long:side>0?.2:.1,short:side<0?.2:.1,
 cut:settings[k].cut,end:time,cooldown:false})
class Storage{
 data=new Map()
 get length(){return this.data.size}
 key(i){return [...this.data.keys()][i]}
 getItem(k){return this.data.get(k)??null}
 setItem(k,v){this.data.set(k,v)}
 removeItem(k){this.data.delete(k)}
}
const storage=new Storage()
const book=new Journal(storage),other=new Journal(storage)
for(const ms of [-1,WINDOW,WINDOW+1])assert.equal(book.observe(settings.bn,quote('bn'),end+ms),null)
assert.equal(book.observe(settings.bn,quote('bn',0),end+5),null)
assert.equal(book.observe(settings.bn,{...quote('bn'),cooldown:true},end+5),null)
assert.throws(()=>book.observe(settings.bn,{...quote('bn'),long:.11},end+1))
assert.throws(()=>book.observe(settings.bn,quote('bn',1,settings.bn.expires+F),settings.bn.expires+F))
assert.equal(storage.length,0)
const bn=book.observe(settings.bn,quote('bn'),end+WINDOW-1)
assert.deepEqual(other.observe(settings.bn,quote('bn',-1),end+WINDOW-1),bn)
assert.equal(storage.length,1)
const okx=book.observe(settings.okx,quote('okx',-1),end)
assert.equal(storage.length,2)
assert.equal(book.observe(settings.bn,quote('bn',1,end+6*F),end+6*F),null)
assert(book.observe(settings.bn,quote('bn',1,end+7*F),end+7*F))
assert.deepEqual(stats(book.list()),{n:0,right:0,delayed:0,pending:3,mean:null})
const bars=Array.from({length:12},(_,j)=>[end+j*F,100+j,115,96,105])
bars[1][1]=106
const expiry=end+HORIZON
assert.throws(()=>book.settle(bn,bars,expiry-1))
for(const bad of [bars.slice(1),[...bars,bars[0]],bars.slice().reverse(),[[end,200,110,96,105],...bars.slice(1)]])
 assert.throws(()=>book.settle(bn,bad,expiry))
assert.equal(book.list().some(r=>r.result),false)
assert(book.settle(bn,bars,expiry))
assert(book.settle(okx,bars,expiry))
assert.equal(other.settle(bn,bars,expiry+999),false)
const restored=new Journal(storage)
const settled=restored.list().filter(r=>r.result)
for(const r of settled){
 const j=judgement(r)
 assert.deepEqual(r.result,{entry:106,finish:105,checked:expiry})
 assert.equal(j.right,r.side===1)
 assert.equal(j.delayed,r.side===-1)
 const buy=r.side>0?106:105,sell=r.side>0?105:106
 const net=1e4*(sell*.9998*.9995-buy*1.0002*1.0005)/106
 assert(Math.abs(j.net-net)<1e-9)
}
assert.equal(stats(restored.list()).n,2)
assert.equal(stats(restored.list('bn')).pending,1)
assert.equal(judgement({...bn,result:{entry:101,finish:101}}).right,false)
const lines=csv(restored.list()).trim().split('\r\n')
assert.equal(lines.length,4)
assert(lines.every(line=>line.split(',').length===18))
assert(lines[1].includes(',pending,'))
storage.setItem(prefix+'bad','{')
assert(new Journal(storage).invalid)
assert.equal(new Journal(storage).list().length,3)
const unavailable=new Journal({setItem(){throw Error('quota')}})
unavailable.observe(settings.bn,quote('bn'),end)
assert(unavailable.volatile&&unavailable.list().length===1)
console.log('PASS capture boundaries, two stores, deduplication, reload, cooldown, settlement and CSV')

const oldFetch=globalThis.fetch,oldClock=Date.now
let now=expiry+3*24*HORIZON,missing=true,reads=0
Date.now=()=>now
const nodes={}
globalThis.document={hidden:false,getElementById:id=>nodes[id]??=( {innerHTML:'',textContent:''} )}
globalThis.localStorage=new Storage()
globalThis.fetch=async url=>{
 const bn=url.includes('binance.com')
 if(url.includes('/time'))return Response.json(bn?{serverTime:now}:{code:'0',data:[{ts:now}]})
 assert(url.includes('limit=12'))
 assert(url.includes(bn?'startTime='+end:'after='+expiry))
 reads++
 const data=bars.map(([t,o,h,l,c])=>bn?[t,o,h,l,c,1,t+F-1,c]:[t,o,h,l,c,100,1,c,'1'])
 if(missing)data.pop()
 return Response.json(bn?data:{code:'0',data:data.reverse()})
}
const first=tracking()
for(const k of ['bn','okx']){
 const q=quote(k,k==='bn'?1:-1)
 first.capture(settings[k],{end,bars:[[end-F]]},q,end+5000)
}
const reopened=tracking()
assert.equal(reopened.book.list().length,2)
document.hidden=true
reopened.retry(true)
assert.equal(reads,0)
document.hidden=false
reopened.retry(true)
await sleep(20)
assert.equal(reads,2)
assert.equal(stats(reopened.book.list()).n,0)
assert(nodes.liveRows.innerHTML.includes('待补查'))
missing=false
nodes.liveRetry.onclick()
await sleep(20)
assert.equal(reads,4)
assert.equal(stats(reopened.book.list()).n,2)
assert(nodes.liveSummary.innerHTML.includes('100.0%'))
assert(nodes.liveRows.innerHTML.includes('延迟后方向错误'))
reopened.retry(true)
await sleep(20)
assert.equal(reads,4)
assert.equal(new Journal(globalThis.localStorage).list().filter(r=>r.result).length,2)
console.log('PASS hidden tab, delayed reopen, failed history, retry, immutable results, view statistics')
globalThis.fetch=oldFetch
Date.now=oldClock
if(process.argv.includes('--live')){
 globalThis.fetch=async url=>new Response((await promisify(execFile)('curl',['-fsS','--max-time','12',url])).stdout)
 for(const k of ['bn','okx']){
  const ts=await exchangeNow(k)
  const t=Math.floor(ts/F)*F-14*F
  // Verify historical boundaries on public data. No entry is recorded or scored.
  const requestRow={...quote(k,1,t),kind:settings[k].kind,start:settings[k].start,venue:k,recorded:t}
  const rows=await candles(requestRow,ts)
  assert.equal(rows.length,12)
  const result=resolveBars(requestRow,rows,ts)
  assert.equal(result.entry,rows[1][1])
  assert.equal(result.finish,rows[11][4])
  console.log('PASS',k,'public candle timestamps',new Date(t).toISOString(),new Date(t+HORIZON).toISOString())
 }
}
