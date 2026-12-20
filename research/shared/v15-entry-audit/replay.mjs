// Reuse the pinned V15 definitions in the board, without the network or UI sections.
import {readFileSync} from 'node:fs'
import {gunzipSync} from 'node:zlib'
import assert from 'node:assert/strict'
const file=path=>readFileSync(new URL(path,import.meta.url))
const src=file('../v21-board/public/legacy.mjs').toString()
const first=src.indexOf('const MARKET='), last=src.indexOf('function monitor(')
assert(first>0 && last>first)
const moduleText=src.slice(first,last)+'\nexport {MODEL,trends,tape14}'
const {MODEL,trends,tape14}=await import('data:text/javascript;base64,'+Buffer.from(moduleText).toString('base64'))
const tape=new Float64Array(file('../../binance.bin').buffer.slice(0))
assert.equal(tape.length,365*288*10)
const tail=k=>JSON.parse(gunzipSync(file('../v22-hold/inputs/bn-'+k+'-5-1797638400000.json.gz')))
const swap=tail('swap'), mark=tail('mark'), idx=tail('idx')
const five=300000, xs=[], hs=[]
function append(t,o,h,l,c,v,q,buy,index,price){
  const i=xs.length
  assert.equal(t,1765843200000+i*five)
  let total=0
  if(i>=5760)for(let k=1;k<=20;k++)total+=xs[i-288*k].v
  xs.push({t,o,h,l,c,v,q,rvol:total?20*v/total:null,index,mark:price,ofi:(2*buy-v)/v})
  if(i%12===11){
    const a=xs.slice(-12)
    hs.push({t:a[0].t,o:a[0].o,h:Math.max(...a.map(x=>x.h)),l:Math.min(...a.map(x=>x.l)),c})
  }
}
for(let i=0;i<tape.length;i+=10)append(...tape.subarray(i,i+10))
for(const [i,z] of swap.entries()){
  assert.equal(z[0],idx[i][0])
  assert.equal(z[0],mark[i][0])
  append(...z.slice(0,6).map(Number),+z[7],+z[9],+idx[i][4],+mark[i][4])
}
assert.equal(xs.length,368*288)
const start=275*288
const out=tape14(xs,trends(hs,hs.length),start-6,MODEL)
const calls=[]
for(let i=start;i<xs.length;i++){
  const s=out[i].call
  if(s){
    const before=hs.slice(0,Math.floor((i+1)/12))
    const short=tape14(xs.slice(0,i+1),trends(before,3),i,MODEL)
    assert.equal(short[i].call,s)
    calls.push([i,s])
  }
}
console.log(JSON.stringify(calls))
