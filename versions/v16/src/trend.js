// V16 uses UTC-aligned closed bars with open timestamps. Shared by research and the phone.
const V16=(()=>{
 const H=3600000,Q=H/4,B=4*H,D=24*H,origin=Date.UTC(2025,11,16);
 const check=(ok,m)=>{if(!ok)throw Error(m)};
 const avg=a=>a.reduce((n,x)=>n+x,0)/a.length;
 // Standard EMA seeded with an SMA. Recompute on a bounded history for reproducible restarts.
 function ema(y,p){
  let z=avg(y.slice(0,p));
  for(let i=p;i<y.length;i++)z+=(y[i]-z)*2/(p+1);
  return z
 }
 function band(y,end){
  const a=y.slice(end-20,end),mid=avg(a),w=2*Math.sqrt(avg(a.map(x=>(x-mid)**2)));
  return {mid,w,hi:mid+w,lo:mid-w}
 }
 function features(xs,i,step){
  const a=xs.slice(Math.max(0,i-299),i+1),y=a.map(b=>b.c),n=a.length;
  if(n<200)return null;
  const c=y.at(-1),fast=ema(y,20),medium=ema(y,50),slow=ema(y,200);
  const s=c>fast&&fast>medium&&medium>slow?1:c<fast&&fast<medium&&medium<slow?-1:0;
  let tr=0,up=0,dn=0,adx=0,plus=0,minus=0,prev=0;
  const atrs=[];
  for(let j=1;j<n;j++){
   const b=a[j],l=a[j-1],u=b.h-l.h,d=l.l-b.l;
   const f=j<=14?1:13/14;
   tr=tr*f+Math.max(b.h,l.c)-Math.min(b.l,l.c);
   up=up*f+(u>d&&u>0?u:0);dn=dn*f+(d>u&&d>0?d:0);
   if(j<14)continue;
   atrs.push(tr/14);
   plus=tr?100*up/tr:0;minus=tr?100*dn/tr:0;
   const dx=plus+minus?100*Math.abs(plus-minus)/(plus+minus):0;
   prev=adx;
   adx=j<=27?adx+dx/14:adx+(dx-adx)/14
  }
  const bb=band(y,n),old=band(y,n-3),atr=atrs.at(-1),base=avg(atrs.slice(-51,-1));
  const mid=Math.sign(bb.mid-old.mid),open=bb.w>old.w;
  const aligned=mid!==0&&mid*(bb.hi-old.hi)>0&&mid*(bb.lo-old.lo)>0;
  const di=Math.sign(plus-minus);
  return {t:a.at(-1).t+step,c,fast,medium,slow,s,adx,prev,plus,minus,di,atr,base,
   mult:atr>base*1.25?3:2.5,bb,open,aligned,mid,strong:adx>25&&di===s?s:0}
 }
 const floor=(t,u)=>Math.floor(t/u)*u;
 function checkBars(xs,step,cut,needFlow=false){
  check(Array.isArray(xs)&&xs.length&&xs.at(-1).t+step===floor(cut,step),'收盘未更新');
  let time=xs[0].t;
  for(const b of xs){
   check(Number.isSafeInteger(b.t)&&b.t===time&&time%step===0&&[b.o,b.h,b.l,b.c].every(x=>Number.isFinite(x)&&x>0)&&
    b.l<=Math.min(b.o,b.c)&&b.h>=Math.max(b.o,b.c),'收盘序列异常');
   if(needFlow)check(Number.isFinite(b.v)&&b.v>0&&Number.isFinite(b.buy)&&b.buy>=0&&b.buy<=b.v,'缺少主动成交量');
   time+=step
  }
 }
 function index(xs,t,step){return (floor(t,step)-xs[0].t)/step-1}
 function context(xs,step){
  const cache=new Map();
  return t=>{
   const i=index(xs,t,step);
   if(!cache.has(i))cache.set(i,features(xs,i,step));
   return cache.get(i)
  }
 }
 const reset=(a,p)=>a.adx<20||!p||Math.sign(a.c-a.fast)!==Math.sign(p.c-p.fast)||a.c===a.fast;
 function anchor(four,cut){
  const get=context(four,B);
  for(let t=floor(cut,B);t>=four[0].t+301*B;t-=B){
   const a=get(t),p=get(t-B);
   if(reset(a,p))return t
  }
  return null
 }
 function trigger(b,before,s,e){
  if(!s||s*(b.c-b.o)<=0)return '';
  const beyond=s>0?b.c>Math.max(...before.map(x=>x.h)):b.c<Math.min(...before.map(x=>x.l));
  if(beyond)return s>0?'突破前 8 根高点':'跌破前 8 根低点';
  if(s*(b.c-e)>0&&(s>0?b.l<=e:b.h>=e))return s>0?'回踩小时均线后收回':'反抽小时均线后回落';
  return ''
 }
 function gate(a,day,h,before,b,blocked){
  const s=a.s;
  if(a.adx<20)return '4 小时 ADX 低于 20，震荡';
  if(blocked)return '4 小时刚穿越均线，等下一根 15 分钟线';
  if(!s)return '4 小时收盘价与三条均线尚未顺排';
  if(a.adx<=25)return '4 小时 ADX 尚未超过 25';
  if(a.di!==s)return '4 小时 DI 与均线方向不同';
  if(!a.open||a.mid!==s)return '布林带尚未顺势扩张';
  if(day?.strong===-s)return '日线强趋势与 4 小时相反';
  if(s*(h.c-h.ema)<=0)return '1 小时收盘未站到顺势一侧';
  if(h.spot*s<=0||h.perp*s<=0)return '现货和永续的 4 小时主动量差未共同确认';
  return trigger(b,before,s,h.ema)?'':'等 15 分钟突破或回测小时均线'
 }
 function trail(s,c,a){
  const p=(c-s*a.atr*a.mult)*10;
  return (s>0?Math.floor(p):Math.ceil(p))/10
 }
 function run({quarter,hour,spot,four,day,cut,start},onFrame){
  check(Number.isSafeInteger(cut)&&cut%Q===0&&Number.isSafeInteger(start)&&start%Q===0&&start<=cut,'复核时间无效');
  for(const [xs,u,f] of [[quarter,Q],[hour,H,true],[spot,H,true],[four,B],[day,D]])checkBars(xs,u,cut,f);
  const get4=context(four,B),getDay=context(day,D);
  const events=[];
  let live=null,ended=null,last=null,hs=null;
  const flow=(xs,t)=>{
   const i=index(xs,t,H);
   check(i>=3,'主动量差历史不足');
   return xs.slice(i-3,i+1).reduce((v,b)=>v+2*b.buy-b.v,0)
  };
  for(let t=start;t<=cut;t+=Q){
   const i=index(quarter,t,Q),b=quarter[i];
   check(i>=8,'15 分钟历史不足');
   const a=get4(t),d=getDay(t);
   check(a&&a.atr>0&&(!d?floor(t,D)-origin<200*D:true),'均线历史不足');
   if(t%B===0)check(a.c===b.c,'4 小时收盘冲突');
   if(t%D===0&&d)check(d.c===b.c,'日线收盘冲突');
   if(hs?.t!==floor(t,H)){
    const k=index(hour,t,H),x=hour[k];
    check(k>=99,'小时历史不足');
    hs={t:x.t+H,c:x.c,ema:ema(hour.slice(k-99,k+1).map(r=>r.c),20),perp:flow(hour,t),spot:flow(spot,t)}
   }
   if(t%H===0)check(b.c===hs.c,'小时收盘冲突');
   const blocked=t%B===0&&reset(a,get4(t-B));
   const before=quarter.slice(i-8,i);
   let why=gate(a,d,hs,before,b,blocked);
   if(live){
    const s=live.s;
    // Test the previous stop first. A new close can only tighten future stops.
    const out=s*(b.c-live.stop)<=0?'15 分钟收盘触及跟踪线':a.adx<20?'4 小时 ADX 低于 20':
     blocked||s*(a.c-a.fast)<=0?'4 小时收盘穿越 EMA20':t>=live.due?'观察到期':'';
    if(out){
     ended={...live,end:t,out,exit:b.c};events.push(ended);live=null;why=out
    }else{
     const best=Math.max(live.best*s,b.c*s)*s;
     const stop=s*Math.max(live.stop*s,s*trail(s,best,a));
     const weak=a.strong!==s||!a.open||a.mid!==s||hs.spot*s<=0||hs.perp*s<=0||d?.strong===-s;
     live={...live,best,stop,phase:weak?'衰减':'延续'}
    }
   }else if(!why){
    const s=a.strong,days=d?.strong===s?10:3,stop=trail(s,b.c,a);
    live={s,t,days,price:b.c,best:b.c,stop,initial:stop,due:t+days*D,phase:'建立',trigger:trigger(b,before,s,hs.ema)};
   }
   last={t,c:b.c,a,d,h:hs,live,ended,why:live?'':why};
   if(onFrame)onFrame(last)
  }
  return {last,events}
 }
 return {run,anchor,checkBars,features,origin,trail}
})();
