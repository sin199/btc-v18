const test=require('node:test'),assert=require('node:assert/strict')
const fs=require('node:fs')
const {Gold}=require('./engine.cjs')
const tape=require('./archive.json'),model=require('./weights.json')
const read=k=>fs.readFileSync(__dirname+'/'+k,'utf8')
const Feed=new Function(read('feed.js')+';return Feed')()
const R=new Function(read('records.js')+';return RecordGold')()
const F=300000
const rows=Gold.run(tape,model)
test('prior decisions are independent of all subsequent candles',()=>{
 for(let i=25;i<rows.length;i+=47){
   const cut=rows[i].t
   const sub=Object.fromEntries(['five','hour','four','day'].map(k=>[k,tape[k].filter(b=>b[0]<=cut)]))
   assert.deepEqual(Gold.run(sub,model).at(-1),rows[i])
 }
})
test('V17 never front-runs, reverses or outlives the originating V15 signal',()=>{
 const evt=R.events(rows)
 assert(evt.some(e=>e.j===2))
 for(const r of rows)if(r.s[2]){
   assert.equal(r.s[2],r.s[0]);assert.equal(r.from[2],r.from[0]+F)
   assert(r.t>=r.from[2]&&r.t<r.due)
 }
})
test('timestamps are closed; stale or mixed-scale quotes cannot be used',()=>{
 assert(Feed.check(tape,tape.at));assert(Feed.fresh(tape,tape.at))
 assert(!Feed.fresh(tape,tape.at+F*2))
 const changed=structuredClone(tape)
 changed.four.at(-1)[4]/=1e4
 assert.throws(()=>Feed.check(changed,tape.at))
 const future=structuredClone(tape);future.five.at(-1)[0]+=F
 assert.throws(()=>Feed.check(future,tape.at))
})
test('outcomes respect delay, maturity, market gaps and flat prices',()=>{
 const t=rows[0].t,prices=new Map(Array.from({length:8},(_,i)=>[t+F*i,3000+(i===0?5:1)]))
 const e={t,s:-1}
 assert.equal(R.score(e,prices,t+6*F,30).text,'待到期')
 assert.equal(R.score(e,prices,t+7*F,30).text,'未中')
 prices.set(t+F,3002);assert(R.score(e,prices,t+7*F,30).hit)
 prices.delete(t+3*F);assert.equal(R.score(e,prices,t+7*F,30).text,'缺价')
})
test('no historical triggers inserted into first observed frame and no duplicates',()=>{
 const r=rows.find(x=>x.from[0]===x.t),d={five:tape.five.filter(q=>q[0]<=r.t)}
 const book=R.append({t:0,prices:[],calls:[]},[r],d,r.t+3000)
 assert.equal(book.calls.length,1)
 assert.deepEqual(R.append(book,[r],d,r.t+10000),book)
 assert.throws(()=>R.append(book,[r],d,r.t+F))
})
