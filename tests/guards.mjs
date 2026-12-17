import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {F,classify} from '../web/engine.mjs'
import {Tape,tick,series} from '../web/market.mjs'
const model=JSON.parse(readFileSync(new URL('../web/okx.json',import.meta.url)))
const end=model.start+F,rows=Array.from({length:289},(_,j)=>{
 const price=45000+j%5
 return [end-(289-j)*F,price,price,price,price,1,price,price,price]
})
const q=classify(model,'okx',rows,end,[[],[]],null,end-F)
assert.equal(q.side,0);assert.equal(q.cooldown,true)
assert.throws(()=>classify(model,'bn',rows,end,[[],[]]))
assert.throws(()=>classify(model,'okx',rows,model.expires+F,[[],[]]))
const bad=structuredClone(rows);bad[20][0]+=1
assert.throws(()=>classify(model,'okx',bad,end,[[],[]]))
const now=Date.now(),good={symbol:'BTCUSDT',time:now,price:'44000'}
assert.throws(()=>tick('bn',{...good,symbol:'ETHUSDT'},now))
assert.throws(()=>tick('bn',good,now+13000))
assert.equal(tick('bn',good,now).price,44000)
const line=[end-F,10,11,9,10,100,1,10,'1']
assert.equal(series('okx',[line,[end,1]],end,F,1,true).length,1)
assert.throws(()=>series('okx',[line,line],end,F,1,true))
assert.throws(()=>series('okx',[[...line.slice(0,-1),'0']],end,F,1,true))
const tape=new Tape()
let id=0
for(const [ts,px] of rows.slice(-12)) for(let j=0;j<5;j++)tape.ingest({instId:'BTC-USDT-SWAP',tradeId:++id,ts:ts+j*60000,px,sz:20,side:'buy'})
const extra=tape.complete(rows)
assert.equal(extra.ready,12);assert.equal(extra.extra.length,14)
assert(Number.isFinite(classify(model,'okx',rows,end,[[],[]],extra.extra).long))
tape.ingest({instId:'BTC-USDT-SWAP',tradeId:id+2,ts:end,px:45000,sz:5,side:'buy'})
assert.equal(tape.complete(rows).ready,0)
const $=s=>readFileSync(new URL('../web/'+s,import.meta.url),'utf8')
const html=$('index.html')
for(const [_,key] of $('app.mjs').matchAll(/(?:show|\$)\('([A-Za-z]+)'/g))assert(html.includes('id="'+key+'"'),key)
const a=JSON.parse($('archive.json'))
for(const [k,n,r,h] of [['bn',553,276,54],['okx',571,293,55]]){
 const z=a.filter(v=>v[0]===k&&v[1]==='R15')
 assert.deepEqual([z.length,z.filter(v=>v[6]).length,z.filter(v=>v[7]).length],[n,r,h])
}
console.log('PASS: stream, time, gaps, expiry, venue, cooldown, archive & DOM references')
