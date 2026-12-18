// node parity.mjs <build> <fixtures> [--live]
import {readFileSync as read} from 'node:fs'
import {promisify} from 'node:util'
import {execFile} from 'node:child_process'
import {resolve} from 'node:path'
import assert from 'node:assert/strict'

const dist=resolve(process.argv[2]),fixtures=resolve(process.argv[3])
const {decide,predictOnset,validate}=await import(dist+'/onset.mjs')
const {snapshot}=await import(dist+'/v18/market.mjs')
const history=JSON.parse(read(dist+'/history.json'))
const params=JSON.parse(read(dist+'/models.json'))
const live=process.argv.includes('--live')
if(live)globalThis.fetch=async url=>new Response((await promisify(execFile)('curl',['-fsS','--max-time','10',url])).stdout)
for(const k of ['bn','okx']){
 const m=params[k],bytes=read(dist+'/v18/'+k+'.json'),bank=JSON.parse(bytes)
 await validate(bank,m,k,bytes)
 await assert.rejects(validate(bank,m,k,bytes.subarray(1)))
 await assert.rejects(validate(bank,m,k==='bn'?'okx':'bn',bytes))
 const {models,bars,begin,expected}=JSON.parse(read(fixtures+'/'+k+'.json'))
 let err=0,last=-100
 const calls=[]
 for(const [i,seg,up,down,x,y] of expected){
  const model=models[seg]
  const q=predictOnset(model,bars.slice(i-begin-288,i-begin+1),[x,y],model.cut)
  err=Math.max(err,Math.abs(up-q.long),Math.abs(down-q.short))
  if(q.side&&i-last>6){calls.push([i,q.side]);last=i}
 }
 assert(err<1e-9)
 assert.deepEqual(calls,history[k].Onset.rows.map(r=>r.slice(0,2)))
 const end=bank.start+300000
 const data={end,bars:bars.slice(-289).map((b,j)=>[end+(j-289)*300000,...b.slice(1)]),htf:[[],[]]}
 const q=decide(bank,m,data)
 assert(Number.isFinite(q.long+q.short))
 assert.throws(()=>decide(bank,m,{...data,end:bank.expires+300000}),/有效期/)
 assert.throws(()=>decide(bank,m,{...data,bars:data.bars.slice(0,-1)}))
 assert.throws(()=>decide(bank,m,data,end+300000))
 assert.equal(decide(bank,m,data,end-6*300000).cooldown,true)
 assert.equal(decide(bank,m,data,end-7*300000).cooldown,false)
 console.log(k,JSON.stringify({rows:expected.length,calls:calls.length,err}))
}
if(live)for(const k of ['bn','okx']){
 try{
  const bank=JSON.parse(read(dist+'/v18/'+k+'.json'))
  const data=await snapshot(bank)
  const x=decide(bank,params[k],data)
  console.log(k,'public feed checked',new Date(x.end).toISOString(),data.bars.length,x.cut)
 }catch(e){console.error(k,e.message);process.exitCode=1}
}
