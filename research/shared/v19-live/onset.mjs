// W08 projected paths only. Never inspect a live quote after the decision close.
import {check, factors, classify, F} from './v18/engine.mjs'
const upper=x=>Math.log1p(x-1e-12), lower=x=>Math.log1p(-x+1e-12)
const U=upper(.01),D=lower(.01),A=upper(.0025),B=lower(.0025)
const X=upper(.0075),Y=lower(.0075),E=upper(.005),G=lower(.005)

export async function validate(m,settings,venue,bytes){
 const digest=await crypto.subtle.digest('SHA-256',bytes)
 const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
 check(settings.kind==='V19-W08'&&settings.venue===venue&&settings.source===hash&&
  settings.start===m.start&&settings.expires===m.expires&&m.venue===venue&&m.kind==='V18-R15'&&
  settings.priceCut===m.price.cut&&Number.isFinite(settings.cut)&&settings.cut>0&&settings.cut<=1&&
  m.bank.length===1024&&m.bank.every(p=>p.length===13&&p.every(Number.isFinite)),'模型版本或校验码不匹配')
}

// Keep the first same-side 1% crossing even if it fails the lead requirement.
export function predictOnset(model,bars,trend,cut){
 const {a,sigma,past}=factors(bars,trend)
 const {rms,w}=model.price
 const logit=a.reduce((sum,x,j)=>sum+w[j]*Math.max(-5,Math.min(5,x/rms[j])),0)
 const bias=2/(1+Math.exp(-logit))-1
 const q=j=>past[23+j]
 let u=-99,d=-99
 for(let t=-11;t<=0;t++){
  const r=q(t)-q(t-12)
  if(r>=U)u=t
  if(r<=D)d=t
 }
 const ku=[],kd=[]
 for(let j=12,hi=0,lo=0;j>=3;j--){
  const base=q(j-12)
  hi=Math.max(hi,base)
  lo=Math.min(lo,base)
  ku[j]=hi-base<A&&j-u>12
  kd[j]=lo-base>B&&j-d>12
 }
 let up=0,down=0,upWeight=0,downWeight=0
 for(const p of model.bank)for(const side of [1,-1]){
  const v=sigma*side,entry=p[12]*v,dir=Math.sign(p[11]-p[12])*side
  const high=Math.max(p[0]*v,p[1]*v),low=Math.min(p[0]*v,p[1]*v)
  let pu=false,pd=false
  for(let j=1;j<=12;j++){
   const r=p[j-1]*v,base=q(j-12),ret=r-base
   if(!pu&&ret>=U){
    pu=true
    if(j>=3&&ku[j]&&high-base<A&&r>=X&&r-entry>=E){up++;upWeight+=dir}
   }
   if(!pd&&ret<=D){
    pd=true
    if(j>=3&&kd[j]&&low-base>B&&r<=Y&&r-entry<=G){down++;downWeight+=dir}
   }
   if(pu&&pd)break
  }
 }
 const long=(up+bias*upWeight)/2048,short=(down+bias*downWeight)/2048
 check([long,short,cut].every(x=>Number.isFinite(x)&&x>=0&&x<=1)&&cut>0,'V19 模型分数异常')
 return {long,short,cut,side:Math.max(long,short)>=cut?Math.sign(long-short):0}
}

export function decide(model,settings,snapshot,last=0){
 const {bars,end,htf}=snapshot
 check(settings.kind==='V19-W08'&&settings.venue===model.venue&&settings.start===model.start&&
  settings.expires===model.expires&&settings.priceCut===model.price.cut,'请重新加载本市场模型')
 check(Number.isSafeInteger(last)&&last>=0&&last%F===0&&last<=end,'冷却记录异常')
 const price=classify(model,settings.venue,bars,end,htf,null,last)
 const result=predictOnset(model,bars,price.trend,settings.cut)
 return {...result,side:price.cooldown?0:result.side,cooldown:price.cooldown,end,close:price.close}
}
