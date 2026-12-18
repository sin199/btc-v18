// Exact archived V15 trigger + V17.1 review, on contiguous history only.
// This adapter is conditional: V15 training label cutoff is unverified.
// It does not emit event alerts; risk is recorded for every valid review candidate.
import fs from 'node:fs'
import readline from 'node:readline'
const text=fs.readFileSync('muse-v15.txt','utf8')
const fn=new Function(text.slice(text.indexOf('const KEY='),text.indexOf('const PATHS='))+fs.readFileSync('v17.js','utf8')+';return {V17,MODEL,trends,levels,fv14,one14}')()
const models=Object.fromEntries(['bn','okx'].map(k=>[k,JSON.parse(fs.readFileSync('v17-'+k+'.json'))]))
const F=300000,H=3600000
function predict(q){
 const k=q.venue,h=q.history[k],m=models[k],i=h.length-2
 if(i<5766||h.at(-1)?.t!==q.t||h.some((r,j)=>j&&r.t-h[j-1].t!==F))return {side:0,status:'missing',reason:'V15 warmup, gap or timestamp'}
 if(k==='bn'&&h.slice(-3).some(r=>r.buy==null))return {side:0,status:'missing',reason:'BN buy volume absent'}
 const xs=h.map(r=>({...r,ofi:k==='bn'&&r.buy!=null?(2*r.buy-r.v)/r.v:null}))
 for(let j=i-6;j<=i+1;j++){
   let sum=0;for(let n=1;n<=20;n++)sum+=xs[j-288*n].v
   xs[j].rvol=20*xs[j].v/sum
 }
 const hs=[]
 for(let j=11;j<xs.length;j++)if((xs[j].t+F)%H===0){
   const a=xs.slice(j-11,j+1);hs.push({t:a[0].t,o:a[0].o,h:Math.max(...a.map(z=>z.h)),l:Math.min(...a.map(z=>z.l)),c:xs[j].c})
 }
 const hours=fn.trends(hs,3)
 let a
 for(let j=i-6;j<=i;j++){
   const f=fn.fv14(xs,j,hours)
   const z=fn.one14(f,fn.MODEL)
   if(j<i&&z.s)return {side:0,status:'ready'}
   if(j===i)a=z
 }
 if(!a.s)return {side:0,status:'ready'}
 const limit=fn.levels(xs[i],a,.1,a.s).limit
 const f=fn.V17.extract(xs,i,a.s,limit,hours.get(Math.floor(q.close_ms/H)*H),k)
 const d=fn.V17.decide(f,m)
 // Include invalid-at-review candidates so they cannot silently vanish from attrition counts.
 const p=1/(1+Math.exp(-(d.danger+m.riskBase)))
 return {side:0,status:'ready',risk_probability:p,risk_candidate:{side:a.s,limit,probability:p,
  threshold_high:d.risk,invalid:d.invalid,reference:f.reference,origin_t:xs[i].t,review_t:q.t,
  horizon_bars:5,danger:d.danger,base_log_odds:m.riskBase}}
}
for await(const line of readline.createInterface({input:process.stdin,crlfDelay:Infinity})){
 const q=JSON.parse(line)
 try{console.log(JSON.stringify(predict(q)))}catch(e){console.log(JSON.stringify({side:0,status:'missing',reason:String(e)}))}
}
