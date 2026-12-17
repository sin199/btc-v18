import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {evaluate,prepare} from '../web/review.mjs'

const read=name=>JSON.parse(readFileSync(new URL('../web/'+name+'.json',import.meta.url)))
const archive=read('archive'),data=read('review')
const book=prepare(archive,data)
const close=(x,y)=>assert(Math.abs(x-y)<1e-8,x+' vs '+y)
const stats={
 bn:{R15:[553,276,54,256,-19.3876066431633],Price:[540,270,52,256,-19.510783987586745]},
 okx:{R15:[571,293,55,259,-17.233996273936945],Price:[571,285,57,259,-18.325061550880367]}
}
let scenarios=0
for(const k of ['bn','okx']){
 const venue=book[k]
 const names=venue.comparisons.all.map(r=>r.method)
 assert.equal(names.includes('V16'),k==='bn')
 for(const model of ['Price','R15']){
  const source=venue[model]
  const historical=evaluate(source,0,5,10,0)
  const [n,right,hits,events,net]=stats[k][model]
  assert.deepEqual([historical.rows.length,historical.correct,historical.hits,historical.events],[n,right,hits,events])
  close(historical.net,net)
  assert.equal(historical.falseAlerts.length,n-hits)
  assert.equal(historical.missed.length,events-hits)
  if(model==='R15'){
   const count=(rows,field,value)=>rows.filter(r=>r[field]===value).length
   assert.equal(count(historical.missed,'detail','below_cut'),k==='bn'?149:152)
   assert.equal(count(historical.missed,'detail','cooldown'),k==='bn'?36:38)
   assert.equal(count(historical.falseAlerts,'reason','noEvent'),k==='bn'?392:411)
   assert.equal(count(historical.falseAlerts,'reason','wrong'),k==='bn'?64:65)
  }
  for(const [side,label] of [[0,'all'],[1,'long'],[-1,'short']]){
   const ref=venue.comparisons[label].find(r=>r.method==='V18')
   for(const [fee,slip] of [[5,2],[2,0],[10,0],[10,5]])for(const delay of [0,5,10]){
    const q=evaluate(source,side,delay,fee,slip)
    const alerts=historical.rows.filter(r=>!side||r.s===side)
    assert.equal(q.rows.length,alerts.length)
    assert.equal(q.events,source.moves.filter(e=>!side||e.s===side).length)
    assert.equal(q.correct,alerts.filter(r=>r.right).length)
    assert.equal(q.hits,alerts.filter(r=>r.hit).length)
    for(const r of q.rows){
     const ratio=r.finish/r.entry
     close(r.net,1e4*r.s*(ratio-1)-slip*(1+ratio)-fee*(1+ratio+r.s*slip/1e4*(1-ratio)))
    }
    if(model==='R15'){
     assert.deepEqual([q.rows.length,q.correct,q.hits,q.events],[ref.n,ref.right,ref.hits,ref.events])
     close(q.net,ref.costs[[delay,fee,slip].join('/')])
    }
    scenarios++
   }
  }
 }
}
const bad=structuredClone(archive)
bad[0][7]=!bad[0][7]
assert.throws(()=>prepare(bad,data))
const corrupt=structuredClone(data)
delete corrupt[archive[0][0]].paths[archive[0][2]]
assert.throws(()=>prepare(archive,corrupt))
console.log('PASS:',scenarios,'venue, model, direction, fee and delay combinations. Archive mismatch rejected.')
