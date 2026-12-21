// Gold edition. Each t is the CLOSE, except for the legacy V16.features adapter.
const Gold=(()=>{
 const F=300000,H=3600000,D=24*H,Q=3*F
 const clamp=x=>Math.max(-5,Math.min(5,x))
 const sum=a=>a.reduce((u,v)=>u+v,0)
 const bar=([t,o,h,l,c])=>({t,o,h,l,c})
 const dot=(m,x)=>x.reduce((v,z,i)=>v+z*m.w[i],m.b)
 const pos=(b)=>b.h>b.l?(2*b.c-b.h-b.l)/(b.h-b.l):0
 function priceVector(xs,i,h) {
   const b=xs[i],c=b.c
   let v=0
   for(let j=i-143;j<=i;j++){
     const change=1e4*Math.log(xs[j].c/xs[j-1].c)
     v=.94*v+.06*change*change
   }
   const sigma=Math.max(1,Math.sqrt(v*6)), r=p=>clamp(1e4*Math.log(c/p)/sigma)
   const sweep=swing(xs,i)
   const x=[h.s,h.ema,(h.plus-h.minus)/100,r(h.fast),r(h.slow),pos(b),r(b.o),sweep]
   let hi=-Infinity,lo=Infinity,path=0,total=0
   for(let n=1;n<=144;n++){
     const k=xs[i+1-n]
     hi=Math.max(hi,k.h);lo=Math.min(lo,k.l);total+=k.c
     path+=Math.abs(Math.log(k.c/xs[i-n].c))
     if(![1,3,6,12,24,48,144].includes(n))continue
     const ret=r(xs[i-n].c)
     x.push(ret,(2*c-hi-lo)/(hi-lo||1),r(total/n),path?Math.log(c/xs[i-n].c)/path:0,Math.tanh(ret),ret*Math.abs(ret))
   }
   const core=[h.s,x[2],x[5],x[6],r(xs[i-3].c),r(xs[i-12].c)]
   for(const z of [h.adx/50,Math.log(sigma/25),Math.abs(core[4])])
     for(const u of core)x.push(u*z)
   return {x,sigma,sweep}
 }
 function review(xs,i,call,h) {
   const b=xs[i],p=xs[i-1],s=call.s,unit=Math.abs(call.price-call.stop)
   const move=s*(b.c-p.c)/unit,pull=s*((s>0?b.l:b.h)-p.c)/unit
   const before=xs.slice(i-48,i)
   const range=sum(before.map(k=>k.h-k.l))/48||unit
   const dist=v=>s*(b.c-v)/unit
   const mean=n=>sum(before.slice(-n).map(k=>k.c))/n
   return [move,Math.abs(move),Math.min(0,move),pull,move-pull,s*pos(b),(b.h-b.l)/range,
     dist(mean(12)),dist(mean(48)),s*(p.c-xs[i-2].c)/unit,s*(p.c-xs[i-4].c)/unit,
     s*h.s,h.adx/50,s*(h.plus-h.minus)/50,Math.log(unit/p.c*1e4)].map(clamp)
 }
 function quarter(xs,i){
   const a=xs.slice(i-2,i+1)
   if(a.length!==3||a[0].t+2*F!==a[2].t)return null
   return {t:a[2].t,o:a[0].o,h:Math.max(...a.map(b=>b.h)),l:Math.min(...a.map(b=>b.l)),c:a[2].c}
 }
 function trendContext(rows,step){
   const arr=rows.map(([t,o,h,l,c])=>({t:t-step,o,h,l,c}))
   let i=-1,value=null
   return t=>{
     let old=i
     while(i+1<arr.length&&arr[i+1].t+step<=t)i++
     if(old!==i)value=V16.features(arr,i,step)
     return value
   }
 }
 function run(data,model={},training){
   const xs=data.five.map(bar),hours=data.hour.map(bar)
   const four=trendContext(data.four,4*H),day=trendContext(data.day,D)
   let iH=-1,h,ema,call=null,v17=null,last=-Infinity,trend=null,trNote='等待完整周期',seen=0
   const frames=[],qs=[]
   for(let i=0;i<xs.length;i++){
     const b=xs[i],t=b.t
     const gap=i>0&&xs[i-1].t+F!==t
     if(gap){call=v17=null;last=-Infinity;seen=0;qs.length=0}
     seen++
     const prev=iH
     while(iH+1<hours.length&&hours[iH+1].t<=t)iH++
     if(iH<149||i<166)continue
     if(!h||prev!==iH){
       h=closedTrend(hours,iH+1,1,hours[iH].t)
       ema=V16.ema(hours.slice(iH-99,iH+1).map(k=>k.c),20)
     }
     const a=four(t),d=day(t)
     const ready=t-h.t<H && h.t<=t
     if(!ready || seen<4) {call=v17=null}
     const {x,sigma,sweep}=priceVector(xs,i,h)
     if(!model.v15){if(ready&&seen>=4)training(t,0,x,sigma,1);continue}
     const z=dot(model.v15,x),move=dot(model.edge,x),s=Math.sign(z)
     const ok=s*move>0&&Math.abs(z)>=model.cut&&(s*h.s>=0||sweep===s)
     if(call&&(t>=call.due||call.s*(b.c-call.stop)<=0)){call=v17=null}
     if(ok&&ready&&seen>=4){
       if(i-last>6){
         const stop=Math.round(b.c*Math.exp(-s*sigma/1e4)*100)/100
         if((b.c-stop)*s>0)call={s,t,price:b.c,stop,due:t+6*F}
         v17=null
       }
       last=i
     }
     if(call&&t===call.t+F){
       const u=review(xs,i,call,h)
       if(training)training(t,2,u,sigma,call.s)
       v17={pass:model.v17?dot(model.v17,u)>0:false,retreat:call.s*(b.c-call.price)<0}
     }
     if(trend&&(t>=trend.due||t-xs[i-1].t>12*H)){
       trend=null;trNote='上段趋势已结束'
     }
     if(t%Q===0){
       const q=quarter(xs,i)
       if(!q)qs.length=0
       if(q&&a&&ready&&t-a.t<4*H){
         const k=a.strong
         const reason=!d?'日线预热中':a.adx<=25?'4 小时 ADX 未超过 25':
           !a.s?'4 小时均线未顺排':!k?'4 小时 DI 未同向':
           !a.open||a.mid!==k?'布林带未顺势扩张':
           d.strong===-k?'日线强趋势反向':k*(h.c-ema)<=0?'小时均线未确认':''
         const test=qs.length>=8?V16.trigger(q,qs.slice(-8),k,ema):''
         if(trend){
           const u=trend.s
           if(u*(b.c-trend.stop)<=0||a.adx<20||u*(a.c-a.fast)<=0){
             trend=null;trNote='趋势跟踪已失效'
           }else{
             trend.best=Math.max(trend.best*u,b.c*u)*u
             trend.stop=u*Math.max(trend.stop*u,V16.trail(u,trend.best,a)*u)
             trNote=k===u&&a.open&&a.mid===u?'趋势延续':'趋势减弱，仍在跟踪'
           }
         }else if(!reason&&test){
           trend={s:k,t,best:b.c,stop:V16.trail(k,b.c,a),due:t+(d.strong===k?10:3)*D}
           trNote=test
         }else trNote=reason||'等待 15 分钟突破或回测'
         qs.push(q);if(qs.length>8)qs.shift()
       }else{trNote='周期缺失，暂停';trend=null}
     }
     const v15=call?.s||0,confirmed=v17?.pass?v15:0
     const state=!ready?'小时线待更新':seen<4?'等待连续收盘':v15?(h.s===v15?'顺小时趋势':sweep===v15?'扫回获支持':'盘中方向成立'):
       !ok?(Math.abs(z)<model.cut?'方向分数不足':s*move<=0?'方向与幅度分歧':'逆势未确认'):'六根内不重复触发'
     const why17=!v15?'等待 V15 触发':!v17?'下一根收盘复核':!confirmed?'未支持原方向':v17.retreat?'回调后支持原方向':'延续获支持'
     frames.push({t,c:b.c,s:[v15,trend?.s||0,confirmed],why:[state,trNote,why17],
       adx:a?+a.adx.toFixed(1):null,hs:h.s,ds:d?.strong??null,ema:+ema.toFixed(2),
       trAt:a?.t||null,from:[call?.t,trend?.t,confirmed?call.t+F:null],due:call?.due})
   }
   return frames
 }
 return {run}
})()
