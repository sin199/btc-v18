const RecordGold=(()=>{
 const F=300000
 function events(rows){
   return rows.flatMap(r=>r.s.flatMap((s,j)=>s&&r.from[j]===r.t?[{t:r.t,j,s}]:[]))
 }
 function score(e,prices,cut,m){
   const end=e.t+(m+5)*60000
   if(end>cut)return {text:'待到期',end}
   for(let t=e.t;t<=end;t+=F)if(!prices.has(t))return {text:'缺价',end}
   const a=prices.get(e.t+F),b=prices.get(end)
   const hit=e.s*(b-a)>0
   return {a,b,end,hit,text:hit?'命中':'未中'}
 }
 function append(old,frames,feed,now){
   const r=frames.at(-1)
   if(now<r.t||now>=r.t+F||old.t>r.t)throw Error('未在本根内完成核验')
   const prices=new Map(old.prices)
   for(const [t,o,h,l,c] of feed.five){
     if(t>r.t||prices.has(t)&&Math.abs(prices.get(t)-c)>.001)throw Error('已记录的收盘价发生修订')
     prices.set(t,c)
   }
   const after=now-30*86400000
   const calls=old.calls.filter(e=>e.t>=after)
   if(old.t!==r.t)calls.push(...events([r]).map(e=>({...e,seen:now})))
   return {t:r.t,prices:[...prices].filter(p=>p[0]>=after),calls}
 }
 return {events,score,append}
})()
