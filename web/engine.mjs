// BTC V18 / R15. Bars are [openTime, open, high, low, close, BTC, quote, index, mark].
export const F=300000
export function check(condition,reason='行情数据无效'){if(!condition)throw Error(reason)}
const sum=x=>x.reduce((a,b)=>a+b,0),avg=x=>sum(x)/x.length,bp=(a,b)=>(a/b-1)*10000
export function factors(b,trend) {
 check(b.length>=289,'缺少 24 小时行情')
 const z=b.slice(-289),c=z.map(r=>r[4]),now=c.at(-1),[t,o,h,l,close,v]=z.at(-1)
 const diff=c.slice(1).map((a,j)=>bp(a,c[j]))
 const sigma2=diff.map(x=>Math.log1p(x/10000)**2)
 const sigma=Math.sqrt((avg(sigma2.slice(-12))+avg(sigma2))/2)
 const vol=n=>Math.sqrt(avg(diff.slice(-n-48,n?-n:undefined).map(x=>x*x)))+.5
 const rms=vol(0),span=Math.max(h-l,.1),loc=(2*close-h-l)/span
 const a=[(close-o)/span,loc,Math.sqrt(v/avg(z.slice(-49,-1).map(r=>r[5])))*loc]
 for(const n of [1,3,12,48,288]){
  const group=z.slice(-n),prev=z.slice(-n-1,-1),m=bp(close,c.at(-n-1))
  const high=g=>Math.max(...g.map(r=>r[2])),low=g=>Math.min(...g.map(r=>r[3]))
  const hi=high(group),lo=low(group)
  a.push(m/rms)
  if(n>1){
   const q=sum(group.map(r=>r[6]))
   a.push((2*close-lo-hi)/Math.max(.1,hi-lo),m/(sum(diff.slice(-n).map(Math.abs))+.1),
    bp(close,q/sum(group.map(r=>r[5])))/rms,
    sum(group.map(r=>(2*r[4]-r[3]-r[2])/Math.max(.1,r[2]-r[3])*r[6]))/q)
  }
  if(n===12||n===48){
   const ph=high(prev),pl=low(prev)
   a.push(Number(l<pl&&close>=pl)-Number(h>ph&&close<=ph),(Math.max(0,bp(close,ph))+Math.min(0,bp(close,pl)))/rms)
  }
 }
 for(const j of [7,8]){
  const d=z.slice(-13).map(r=>bp(r[4],r[j]))
  a.push(d.at(-1),d.at(-1)-avg(d.slice(-13,-1)),avg(d.slice(-6)))
 }
 a.push(bp(close,c.at(-4))/rms-bp(c.at(-4),c.at(-7))/vol(3),...trend)
 check(a.length===37&&a.every(Number.isFinite)&&sigma>0,'特征未通过核验')
 return {a,sigma,past:c.slice(-24).map(x=>Math.log(x/now))}
}
export function predict(model,b,trend,extra=null){
 const {a,sigma,past}=factors(b,trend)
 const spec=extra?model.full:model.price
 if(extra)a.push(...extra)
 check(spec.w.length===a.length&&a.every(Number.isFinite)&&model.bank.length===1024,'模型输入不符')
 const logit=sum(a.map((x,j)=>spec.w[j]*Math.max(-5,Math.min(5,x/spec.rms[j]))))
 const bias=2/(1+Math.exp(-logit))-1
 let u=-99,d=-99
 const q=j=>past[23+j],up=x=>Math.log1p(x-1e-12),dn=x=>Math.log1p(-x+1e-12)
 const U=up(.01),D=dn(.01),A=up(.0025),B=dn(.0025),X=up(.0075),Y=dn(.0075),E=up(.005),G=dn(.005)
 for(let t=-11;t<=0;t++){const r=q(t)-q(t-12);if(r>=U)u=t;if(r<=D)d=t}
 const ku=[],kd=[]
 for(let j=12,hi=0,lo=0;j>=2;j--){
  const p=q(j-12);hi=Math.max(hi,p);lo=Math.min(lo,p)
  ku[j]=hi-p<A&&j-u>12;kd[j]=lo-p>B&&j-d>12
 }
 const counts=[0,0,0,0]
 for(const p of model.bank)for(const side of [1,-1]){
  const v=sigma*side,entry=p[12]*v,dir=Math.sign(p[11]-p[12])*side
  let pu=false,pd=false
  for(let j=1;j<=12;j++){
   const r=p[j-1]*v,ret=r-q(j-12)
   if(!pu&&ret>=U){if(ku[j]&&r>=X&&r-entry>=E){counts[0]++;counts[2]+=dir}pu=true}
   if(!pd&&ret<=D){if(kd[j]&&r<=Y&&r-entry<=G){counts[1]++;counts[3]+=dir}pd=true}
  }
 }
 const long=(counts[0]+bias*counts[2])/2048,short=(counts[1]+bias*counts[3])/2048
 check([long,short,spec.cut].every(x=>Number.isFinite(x)&&x>=0&&x<=1),'模型分数异常')
 return {long,short,cut:spec.cut,side:Math.max(long,short)>=spec.cut?Math.sign(long-short):0}
}
export function classify(model,venue,b,end,htf,extra=null,last=0){
 check(model.kind==='V18-R15'&&model.venue===venue,'模型与市场不匹配')
 check(end>model.start&&end<=model.expires,'模型不在校准有效期内')
 check(b.at(-1)[0]+F===end&&b.every((r,i)=>r[0]===end-F*(b.length-i)),'收盘时点不符')
 const trend=[12,48].map((n,i)=>{
  const interval=n*F
  let [c,fast,slow]=model.ema[n],next=model.start
  for(const row of htf[i]){
   if(row[0]<model.start||row[0]+interval>end)continue
   check(row[0]===next,'大周期行情缺口')
   next+=interval;c=row[4];fast+=(c-fast)*2/21;slow+=(c-slow)*2/51
  }
  check(next===Math.floor(end/interval)*interval,'大周期行情未齐')
  return c>fast&&fast>slow?1:c<fast&&fast<slow?-1:0
 })
 const score=predict(model,b,trend,extra)
 check(last<=end,'记录时间异常')
 const cooldown=last>0&&last<end&&end-last<=6*F
 return {...score,trend,cooldown,side:cooldown?0:score.side,end,close:b.at(-1)[4]}
}
