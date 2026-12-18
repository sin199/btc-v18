// Synthetic clock and exchanges. No browser storage and no HTTP in this test.
import assert from 'node:assert/strict'
import {readFileSync as read} from 'node:fs'
import {resolve} from 'node:path'
import {createRequire} from 'node:module'
const {parseJournal}=createRequire(import.meta.url)('../btc-brief/brief.js')
const root=resolve(process.argv[2])
const {evidence,tally,tracker,paintForward}=await import(root+'/forward.mjs')
const {feed,cooldown}=await import(root+'/live.mjs')
const html=read(root+'/index.html','utf8')
const models=JSON.parse(html.match(/data-models='([^']+)'/)[1])
const hash=html.match(/data-hash="([a-f0-9]{64})"/)[1]
assert.deepEqual(models,JSON.parse(read(root+'/models.json')))
const F=300000,T=models.bn.start+300*F,H=12*F
let now=T+1100,visible=true,fail=false
const block=new Map()
const storage={get length(){return block.size},key:i=>[...block.keys()][i],
  getItem:k=>block.get(k)??null,setItem:(k,v)=>block.set(k,v)}
const bars=(end,n=12)=>Array.from({length:n},(_,i)=>[end-(n-i)*F,100,103,97,102])
const make=(t,side)=>({end:t,side,long:side>0?.7:.03,short:side<0?.69:.04,
  close:100,cooldown:false,cut:models.bn.cut})
const data=(t,at=t+500)=>({end:t,bars:bars(t),trade:{t:at,price:101},delta:0})
const opts={storage,hash,models,visible:()=>visible,wall:()=>now,clock:async()=>now,
  history:async r=>bars(r.end+H).slice(fail?1:0)}
const a=tracker(opts)
function observe(log,t,side,delay=100,last=0){
  const q=make(t,side)
  log.inspect(models.bn,{...data(t),bars:bars(t,1)},q,t+delay,last)
}
observe(a,T,1,90000)
observe(a,T,1,-1)
visible=false
observe(a,T,1)
visible=true
assert.equal(a.list('bn').length,0)
assert.equal(a.coverage('bn').n,0)
observe(a,T-F,0)
observe(a,T,1,1000.5)
observe(a,T,-1,2500)
observe(a,T,1,89999)
assert.deepEqual(a.coverage('bn'),{n:2,span:2})
assert.equal(a.list('bn').length,1)
assert.equal(a.list('bn')[0].side,1)
assert.equal(a.list('bn')[0].recorded,T+1000)
assert.equal(a.list('okx').length,0)
assert.equal(a.list('bn')[0].result,undefined)
assert.equal(evidence(a.list('bn')).range,null)
assert.equal(parseJournal(a.exportCSV('bn')).bn.pending,1)
const reloaded=tracker(opts)
assert.deepEqual(a.list('bn'),reloaded.list('bn'))
observe(reloaded,T+7*F,-1)
observe(reloaded,T+14*F,1,20,T+14*F)
assert.equal(reloaded.list('bn').length,2)
assert.deepEqual(reloaded.coverage('bn'),{n:4,span:16})
now=T+H-1
await reloaded.retry('bn',true)
assert.equal(tally(reloaded.list('bn')).n,0)
now++
fail=true
await reloaded.retry('bn',true)
assert.equal(tally(reloaded.list('bn')).n,0)
fail=false
await reloaded.retry('bn',true)
assert.equal(tally(reloaded.list('bn')).n,1)
assert.equal(tally(reloaded.list('bn')).right,1)
now=T+H+7*F
reloaded.inspect(models.bn,data(now),make(now,0),now,0)
const settled=reloaded.list('bn')
assert.equal(tally(settled).n,2)
assert.equal(tally(settled).pending,0)
assert.equal(tally(settled).right,1)
assert.equal(tally(settled).wins,1)
assert.equal(evidence(settled).n,1)
assert.deepEqual(evidence(settled).range,[0,1])
assert.equal(parseJournal(reloaded.exportCSV('bn')).bn.rows.length,2)
assert.deepEqual(tracker(opts).list('bn'),settled)
assert.equal(tracker({...opts,hash:'other-version'}).list('bn').length,0)
const pending={...settled[1],end:T+H,result:null}
const after={...settled[1],end:T+2*H}
assert.equal(evidence([...settled,pending,after]).n,1)
assert.equal(evidence([...settled,{...pending,result:after.result},after]).n,3)
const wins=Array.from({length:250},(_,i)=>({...settled[1],end:T+i*H}))
const even=wins.map((r,i)=>({...r,side:i%2?-1:1}))
assert(evidence(wins).range[0]>.5)
assert(evidence(even).range[0]<.5 && evidence(even).range[1]>.5)
assert.equal(evidence(wins,false).range,null)
const failed=tracker({...opts,storage:{setItem(){throw Error('quota')},getItem(){return null}}})
observe(failed,T,1)
assert(!failed.usable)
const broken=tracker(opts)
const key=[...block.keys()].find(s=>s.endsWith('.bn.'+T))
broken.changed({key,newValue:'{'})
assert(!broken.usable)
const tab=tracker(opts)
tab.changed({key,newValue:JSON.stringify({...settled[1],result:{...settled[1].result,finish:10}})})
assert(!tab.usable)
assert.deepEqual(tab.list('bn'),settled)
const nodes=Object.fromEntries([...html.matchAll(/\sid="([^"]+)"/g)].map(m=>[m[1],{}]))
const doc={getElementById:k=>nodes[k]}
paintForward(doc,reloaded,'bn')
assert.match(nodes.observed.textContent,/2 条已核对/)
assert.match(nodes.overall.textContent,/50.0%/)
assert(!nodes.exportLive.disabled)
paintForward(doc,reloaded,'okx')
assert(nodes.exportLive.disabled)
assert.equal(nodes.verdict.textContent,'等待样本')
const fresh=tracker({...opts,hash:'integration'})
now=T+2000
const live=feed({now:()=>now,book:cooldown(null),load:async k=>({bank:{venue:k},settings:models[k]}),
  scan:async()=>data(T,now),judge:(bank,m)=>({...make(T,-1),cut:m.cut}),inspect:fresh.inspect})
live.resume()
await Promise.all([live.refresh('okx',true),live.refresh('bn',false)])
for(const k of ['okx','bn'])assert.equal(fresh.list(k).length,1)
live.invalidate('bn');await live.refresh('bn')
assert.equal(fresh.list('bn').length,1)
assert.equal(fresh.list('bn')[0].side,-1)
console.log('PASS prospective timing, overlap, missing prefix, settlement, storage, CSV and both live feeds')
