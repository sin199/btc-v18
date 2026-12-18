// Release data, cost matrix, view controls and synthetic clock. No browser or exchange needed.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {resolve} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
const dist=resolve(process.argv[2])
const read=name=>readFileSync(dist+'/'+name,'utf8')
const html=read('index.html')
const db=JSON.parse(read('history.json'))
const {evaluate}=await import(dist+'/review.mjs')
const csv=readFileSync(new URL('../w08-onset/results/Onset/summary.csv',import.meta.url),'utf8').trim().split(/\r?\n/)
const fields=csv.shift().split(',')
for(const line of csv){
 const parts=line.split(',')
 const r=Object.fromEntries(fields.map((f,i)=>[f,parts[i]]))
 const m=r.policy==='Candidate'?'Onset':'Price'
 for(const delay of [0,5,10])for(const [fee,slip] of [[2,0],[5,2],[10,0],[10,5]]){
  const q=evaluate(db[r.venue][m],+r.side,delay,fee,slip)
  assert.deepEqual([q.n,q.events,q.hits.length,q.early.length,q.falseAlerts.length],
    [+r.sent,+r.events,+r.hits,+r.early,+r.unmatched])
  let total=0
  for(const row of q.rows){
   const ratio=row.finish/row.entry
   total+=row.s*(ratio-1)*1e4-slip*(1+ratio)-fee*(1+ratio+row.s*(1-ratio)*slip/1e4)
  }
  assert(Math.abs(total/q.n-q.net)<1e-8)
  if(delay===5&&fee===5&&slip===2){
   assert(Math.abs(q.net-r.net_bp)<1e-8)
   assert(Math.abs(q.correct/q.n-r.accuracy)<1e-10)
  }
 }
}
assert.equal(csv.length,12)
console.log('144 calculations passed including all 12 W08 summary rows')

function element(id,dataset={}){
 return {id,dataset,value:'',hidden:false,innerHTML:'',classList:{toggle(){}},
  setAttribute(){},removeAttribute(){},replaceChildren(){},getBoundingClientRect:()=>({width:0,height:0})}
}
const parts=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1])
const ids=Object.fromEntries(parts.map(id=>[id,element(id)]))
assert.equal(parts.length,Object.keys(ids).length)
const groups={}
for(const attr of ['model','tab','n']){
 const nodes=[...html.matchAll(new RegExp('data-'+attr+'="([^"]+)"','g'))].map(x=>element(null,{[attr]:x[1]}))
 groups['[data-'+attr+']']=nodes
}
for(const [id,val] of Object.entries({filter:'0',delay:'5',cost:'5/2',outcome:'rows'}))ids[id].value=val
let tick,visible,fail=false
const start=JSON.parse(read('models.json')).bn.start
let now=start+315000
Date.now=()=>now
globalThis.document={getElementById:id=>{assert(ids[id],id);return ids[id]},
 querySelectorAll:selector=>groups[selector],addEventListener:(_,f)=>{visible=f},hidden:false}
globalThis.ResizeObserver=class{observe(){}}
globalThis.Option=class{}
globalThis.setInterval=fn=>{tick=fn}
globalThis.fetch=async url=>{
 if(!url.startsWith('https://'))return new Response(read(url))
 if(fail)throw Error('断流测试')
 const bn=url.includes('binance.com')
 const bar=Array.from({length:289},(_,i)=>{
  const t=start+(i-288)*300000,c=45000+(i%7)*10
  return bn?[t,c,c+5,c-5,c,1,t+299999,c]:[t,c,c+5,c-5,c,100,1,c,'1']
 })
 const data=url.includes('/time')?(bn?{serverTime:now}:[{ts:now}]):
   url.includes('ticker')?(bn?{symbol:'BTCUSDT',time:now,price:45000}:
    [{instId:'BTC-USDT-SWAP',instType:'SWAP',ts:now,last:45000}]):
   /1[hH]/.test(url)?(bn?[]:[[start,1,1,1,1,1,1,1,'0']]):bar
 return Response.json(bn?data:{code:'0',data})
}
await import(dist+'/app.mjs')
async function wait(){
 for(let i=0;i<150&&ids.refresh.disabled;i++)await sleep(10)
 assert.equal(ids.refresh.disabled,false)
}
await wait()
assert.equal(ids.state.textContent,'报价已核验',ids.why.textContent)
assert.match(ids.lead.textContent,/37 \/ 259/)
groups['[data-model]'][1].onclick()
assert.match(ids.lead.textContent,/27 \/ 259/)
ids.bn.onclick()
await wait()
assert.equal(ids.state.textContent,'报价已核验',ids.why.textContent)
groups['[data-model]'][0].onclick()
assert.match(ids.lead.textContent,/29 \/ 256/)
for(const b of groups['[data-tab]'])b.onclick()
assert(ids.lost.innerHTML.includes('details')&&ids.bench.innerHTML.includes('V18'))
ids.filter.value='-1'
ids.filter.onchange()
assert(ids.metrics.innerHTML.includes('280')||ids.metrics.innerHTML.includes('132'))
document.hidden=true
visible()
assert.equal(ids.long.textContent,'—')
document.hidden=false
fail=true
visible()
await wait()
assert.equal(ids.call.textContent,'暂停')
assert.equal(ids.quote.textContent,'—')
assert.equal(ids.short.textContent,'—')
fail=false
ids.refresh.onclick()
await wait()
now+=13000
tick()
assert.equal(ids.call.textContent,'暂停')
assert.equal(ids.long.textContent,'—')
console.log('Clock, view selection, feed loss, resume and stale quote guards passed')
