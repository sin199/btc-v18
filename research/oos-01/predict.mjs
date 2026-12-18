// Pure offline inference. Inputs are a normalized JSON stream prepared by predict.py.
import fs from 'node:fs'
import {predict,classify,F} from '../../web/engine.mjs'
import assert from 'node:assert/strict'
import path from 'node:path'
const [input,history,out]=process.argv.slice(2)
const {venue:k,mode,bars,extras,freeze,asof,fixture}=JSON.parse(fs.readFileSync(input))
const model=JSON.parse(fs.readFileSync(new URL('../../web/'+k+'.json',import.meta.url)))
const neutral=structuredClone(model)
for(const spec of [neutral.price,neutral.full]){spec.w=spec.w.map(()=>0);spec.cut=freeze.models[k].neutral_cut}
const src=path.join(history,'versions/v17/src')
const original=fs.readFileSync(path.join(src,'muse-v15.txt'),'utf8')
const fn=new Function(original.slice(original.indexOf('const KEY='),original.indexOf('const PATHS='))+fs.readFileSync(path.join(src,'v17.js'),'utf8')+';return {V17,MODEL,trends,tape14,levels,fv14,one14}')()
const risk=JSON.parse(fs.readFileSync(path.join(src,'v17-'+k+'.json')))
let last={Neutral:0,V18:0}, ema=[12,48].map(n=>[...model.ema[n]])
let run=[], xs=[], hs=[], hours=new Map(), prior=-Infinity, pending=null, results=[]
let riskReady=true, trendReady=true, prefixAvailable=0
for(let i=0;i<bars.length;i++){
 const b=bars[i],t=b[0],end=t+F
 if(i&&t!==bars[i-1][0]+F){run=[];riskReady=false;if(t>=model.start)trendReady=false;pending=null}
 run.push(b)
 const x={t,o:b[1],h:b[2],l:b[3],c:b[4],v:b[5],q:b[6],index:b[7],mark:b[8],ofi:k==='bn'?(2*b[9]-b[5])/b[5]:null}
 xs.push(x)
 if(xs.length>5760){let sum=0;for(let j=1;j<=20;j++)sum+=xs[xs.length-1-288*j].v;x.rvol=20*x.v/sum}
 if(end%3600000===0&&run.length>=12){
  let a=run.slice(-12);hs.push({t:a[0][0],o:a[0][1],h:Math.max(...a.map(z=>z[2])),l:Math.min(...a.map(z=>z[3])),c:b[4]})
  if(hs.length>=150){let h=fn.trends(hs,1).get(end);hours.set(end,h)}
 }
 const archived=t<model.start
 if(archived && i<bars.length && xs.length<=5760)continue
 if(!archived)prefixAvailable=Math.max(prefixAvailable,asof[t]??Infinity)
 const fresh=archived || fixture || (asof[t]>=end && prefixAvailable<=end+60000)
 if(!fresh&&!fixture){pending=null;prior=xs.length-1}
 if(archived){
  const j=xs.length-1
  if(riskReady&&j>=5760){const f=fn.fv14(xs,j,hours),a=fn.one14(f,fn.MODEL);if(a.s)prior=j}
  continue
 }
 for(const [j,n] of [12,48].entries())if(end%(n*F)===0){
  const a=ema[j];a[0]=b[4];a[1]+=(a[0]-a[1])*2/21;a[2]+=(a[0]-a[2])*2/51
 }
 if(end>model.expires)break
 const trend=ema.map(([c,f,s])=>c>f&&f>s?1:c<f&&f<s?-1:0)
 const record={t,end,venue:k,mode,fixture,status:'missing',models:{},risk:null,available_ms:asof[t]}
 const extra=mode==='full'?extras[t]:null
 if(fresh&&trendReady&&run.length>=289&&(mode!=='full'||extra)){
  for(const [name,m] of [['Neutral',neutral],['V18',model]]){
   const z=predict(m,run,trend,extra)
   const cooldown=last[name]&&end-last[name]<=6*F
   const side=cooldown?0:z.side
   if(side)last[name]=end
   record.models[name]={...z,side,cooldown:!!cooldown}
  }
  record.status='ready'
 }
 if(riskReady&&fresh&&xs.length>5760){
  const j=xs.length-1
  if(pending&&pending.i===j-1){
   const {i,s,limit}=pending
   const f=fn.V17.extract(xs,i,s,limit,hours.get(Math.floor(end/3600000)*3600000),k)
   const d=fn.V17.decide(f,risk)
   record.risk={origin_t:f.t,review_t:f.at,due:f.due,side:s,limit,reference:f.reference,move:f.move,shock:f.shock,
       distance:s*(f.reference-limit)/f.reference,volatility:Math.sqrt(run.slice(-49).slice(1).reduce((v,z,j)=>v+Math.log(z[4]/run.slice(-49)[j][4])**2,0)/48),
       ...d,p:1/(1+Math.exp(-(d.danger+risk.riskBase)))}
   pending=null
  }
  const f=fn.fv14(xs,j,hours), a=fn.one14(f,fn.MODEL)
  if(a.s&&j-prior>6)pending={i:j,s:a.s,limit:fn.levels(x,f,.1,a.s).limit}
  if(a.s)prior=j
 }
 results.push(record)
}
fs.writeFileSync(out,results.map(x=>JSON.stringify(x)).join('\n')+'\n',{flag:'wx'})
