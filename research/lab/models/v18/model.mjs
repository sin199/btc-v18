// Deployment price baseline, using unchanged engine and frozen manifests copied by baseline.py.
import fs from 'node:fs'
import readline from 'node:readline'
import {predict,F} from './engine.mjs'
const models=Object.fromEntries(['bn','okx'].map(k=>[k,JSON.parse(fs.readFileSync(k+'.json'))]))
const settings=JSON.parse(fs.readFileSync('settings.json'))
for await(const line of readline.createInterface({input:process.stdin,crlfDelay:Infinity})){
 const q=JSON.parse(line),m=structuredClone(models[q.venue]),h=q.history[q.venue]
 const missing=reason=>console.log(JSON.stringify({status:'missing',side:0,reason}))
 if(q.close_ms<=m.start||q.close_ms>m.expires||h.length<289){missing('expiry/warm-up');continue}
 const rows=h.map(r=>[r.t,r.o,r.h,r.l,r.c,r.v,r.q,r.index,r.mark])
 if(rows.some((r,i)=>i&&r[0]-rows[i-1][0]!==F)||rows[0][0]>m.start){missing('gap or EMA anchor absent');continue}
 const trend=[12,48].map(n=>{
   let [c,f,s]=m.ema[n]
   for(const r of rows)if(r[0]>=m.start&&(r[0]+F)%(n*F)===0){c=r[4];f+=(c-f)*2/21;s+=(c-s)*2/51}
   return c>f&&f>s?1:c<f&&f<s?-1:0
 })
 if(settings.neutral){m.price.w=m.price.w.map(()=>0);m.price.cut=settings.cuts[q.venue]}
 const z=predict(m,rows,trend)
 console.log(JSON.stringify({status:'ready',side:z.side,score:Math.max(z.long,z.short)}))
}
