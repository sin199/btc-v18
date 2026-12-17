// Closed-bar replay with frozen Kronos outputs. No downloads, scheduling or account calls.
const fs=require('node:fs'), crypto=require('node:crypto'),assert=require('node:assert/strict')
const v=require('../../muse/v15.cjs')
const input=fs.readFileSync(__dirname+'/../../../research/okx.bin')
assert.equal(crypto.createHash('sha256').update(input).digest('hex'),'5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82')
const rows=new Float64Array(input.buffer,input.byteOffset,input.length/8)
const xs=[],hs=[],F=300000
for(let j=0;j<rows.length;j+=9){
 const [t,o,h,l,c,v,q,index,mark]=rows.subarray(j,j+9)
 const i=xs.length
 let sum=0
 if(i>=20*288)for(let d=1;d<=20;d++)sum+=xs[i-d*288].v
 xs.push({t,o,h,l,c,v,q,index,mark,rvol:sum?v*20/sum:null})
 if(i%12===11){const a=xs.slice(-12);hs.push({t:a[0].t,o:a[0].o,h:Math.max(...a.map(x=>x.h)),l:Math.min(...a.map(x=>x.l)),c})}
}
const saved=new Map()
for(let n=0;n<4;n++){
 for(const row of fs.readFileSync(__dirname+'/run'+n+'.jsonl','utf8').trim().split('\n')){
  const result=JSON.parse(row)
  assert(!saved.has(result.cut))
  saved.set(result.cut,result)
 }
}
assert.equal(saved.size,782)
async function replay(){
 v.verify()
 const state=v.newState()
 for(let i=275*288;i<xs.length;i++){
  const cut=xs[i].t+F,j=Math.floor((i+1)/12)
  const z={xs:xs.slice(i-259,i+1),hs:hs.slice(j-180,j),cut,at:cut+15000,
   q:{at:cut+14900,price:xs[i].c},ofi:null,book:null}
  const a=await v.evaluatePair(state,z,{clock:()=>z.at+2000,predict:async bars=>{
   assert.equal(bars.at(-1)[0]+F,cut)
   return saved.get(cut)
  }})
  if(a.notify)assert.equal((await v.evaluatePair(state,z)).notify,false)
 }
 const done=state.rows.filter(r=>r.hit!==null)
 assert.equal(state.rows.length,783)
 assert.equal(done.length,782)
 assert.equal(done.filter(r=>r.hit===1).length,436)
 for(const r of done)assert.deepEqual(r.k.paths,saved.get(r.t).final)
 assert.equal(v.auditCSV(done)===fs.readFileSync(__dirname+'/V15.csv','utf8'),true,'historical audit CSV changed')
 console.log('V15 PASS: 25,920 closed bars, 782 settled forecasts, one pending. Frozen Kronos outputs.')
}
replay().catch(e=>{console.error(e);process.exitCode=1})
