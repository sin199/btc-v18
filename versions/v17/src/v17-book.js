// Separate research ledger. Never backdate a quote or count a replay as a live observation.
const observerBook=(()=>{
 const F=300000,D=86400000;
 function checked(book){
  if(!Array.isArray(book)||book.some((r,i)=>!r||!Number.isSafeInteger(r.at)||r.at%F||r.due!==r.at+5*F||
   ![1,-1].includes(r.s)||!Number.isFinite(r.quote)||r.quote<=0||!Number.isSafeInteger(r.tradeTime)||
   r.tradeTime<r.at||r.tradeTime>=r.at+90000||!Number.isFinite(r.limit)||r.limit<=0||
   typeof r.pass!=='boolean'||typeof r.risk!=='boolean'||(r.finish!=null&&(!Number.isFinite(r.finish)||r.finish<=0))||
   (i&&book[i-1].at>=r.at)))throw Error('V17 复核记录异常');
  return book
 }
 function update(book,rows,z,at){
  const {xs,q,cut}=z;
  if(!Number.isSafeInteger(cut)||cut%F||xs.at(-1).t+F!==cut||at<cut||at>=cut+F||
   !q||q.at<cut||q.at>at+1500||at-q.at>=12000||!(q.price>0))throw Error('V17 成交过期');
  const next=checked(book).filter(r=>r.at>=cut-90*D).map(r=>({...r}));
  if(next.at(-1)?.at>cut)throw Error('V17 时间倒退');
  for(const r of next){
   if(r.finish!=null||cut<r.due)continue;
   const b=xs[(r.due-F-xs[0].t)/F];
   if(b?.t===r.due-F&&Number.isFinite(b.c)&&b.c>0)r.finish=b.c
  }
  const t=rows.find(r=>r.at===cut&&!r.invalid);
  if(t&&at<cut+90000&&q.at<cut+90000&&next.at(-1)?.at!==cut&&(q.price-t.limit)*t.s>0){
   next.push({at:t.at,due:t.due,s:t.s,quote:q.price,tradeTime:q.at,limit:t.limit,pass:t.pass,risk:t.risk,finish:null})
  }
  return checked(next)
 }
 function summary(book,cut){
  const recent=book.filter(r=>r.at>=cut-90*D&&r.at<=cut);
  const settled=recent.filter(r=>r.finish!=null&&r.due<=cut);
  const results=a=>({n:a.length,correct:a.filter(r=>(r.finish-r.quote)*r.s>0).length});
  return {all:results(settled),selected:results(settled.filter(r=>r.pass)),waiting:recent.filter(r=>r.due>cut).length,missing:recent.length-settled.length-recent.filter(r=>r.due>cut).length}
 }
 return {checked,update,summary}
})();
