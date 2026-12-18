// Source-parity smoke test on existing archive (not OOS).
import fs from 'node:fs'
import path from 'node:path'
import {spawnSync} from 'node:child_process'
import assert from 'node:assert/strict'
const [pkg,input]=process.argv.slice(2)
const F=300000,H=3600000,txt=fs.readFileSync(path.join(pkg,'muse-v15.txt'),'utf8')
const original=new Function(txt.slice(txt.indexOf('const KEY='),txt.indexOf('const PATHS='))+fs.readFileSync(path.join(pkg,'v17.js'),'utf8')+';return {V17,MODEL,trends,levels,fv14,one14,tape14}')()
const history=JSON.parse(fs.readFileSync(input))
for(const k of ['bn','okx']){
 const m=JSON.parse(fs.readFileSync(path.join(pkg,'v17-'+k+'.json'))),rows=history[k]
 const xs=rows.map(r=>({...r,ofi:k==='bn'?(2*r.buy-r.v)/r.v:null}))
 for(let j=5760;j<xs.length;j++){let sum=0;for(let n=1;n<=20;n++)sum+=xs[j-288*n].v;xs[j].rvol=20*xs[j].v/sum}
 const hs=[]
 for(let j=11;j<xs.length;j++)if((xs[j].t+F)%H===0){const a=xs.slice(j-11,j+1);hs.push({t:a[0].t,o:a[0].o,h:Math.max(...a.map(z=>z.h)),l:Math.min(...a.map(z=>z.l)),c:xs[j].c})}
 const hours=original.trends(hs,hs.length),tape=original.tape14(xs,hours,5766,original.MODEL)
 const req=[],expected=[]
 for(let j=5767;j<xs.length;j++){
   const a=tape[j-1],s=a.call
   if(!s&&req.length>0)continue
   const q={venue:k,t:xs[j].t,close_ms:xs[j].t+F,history:{[k]:rows.slice(0,j+1)}};req.push(q)
   if(!s){expected.push(null);continue}
   const limit=original.levels(xs[j-1],a,.1,s).limit
   const f=original.V17.extract(xs,j-1,s,limit,hours.get(Math.floor(q.close_ms/H)*H),k)
   const d=original.V17.decide(f,m)
   expected.push({side:s,limit,danger:d.danger,probability:1/(1+Math.exp(-(d.danger+m.riskBase))),invalid:d.invalid})
 }
 assert(expected.some(Boolean),'archive slice must contain candidates')
 const p=spawnSync(process.execPath,['model.mjs'],{cwd:pkg,input:req.map(x=>JSON.stringify(x)).join('\n')+'\n',maxBuffer:64*1024*1024})
 assert.equal(p.status,0,p.stderr?.toString())
 const actual=p.stdout.toString().trim().split('\n').map(JSON.parse);assert.equal(actual.length,expected.length)
 for(let i=0;i<actual.length;i++){
   assert.equal(actual[i].status,'ready',actual[i].reason)
   if(!expected[i])assert.equal(actual[i].risk_candidate,undefined)
   else for(const [key,value] of Object.entries(expected[i])){
      const got=actual[i].risk_candidate[key]
      if(typeof value==='number')assert(Math.abs(value-got)<1e-11,key)
      else assert.equal(got,value,key)
   }
 }
 console.log(k, 'source-parity reviewed rows',actual.length,'risk candidates',expected.filter(Boolean).length)
}
