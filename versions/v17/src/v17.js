// V17.1 • one immutable decision on the first completed bar after a V15 trigger.
// Shared by the Binance dashboard, OKX offline observer and walk-forward replay.
const V17=(()=>{
 const F=300000,H=3600000;
 function valid(ok,msg='V17 行情字段不完整'){if(!ok)throw Error(msg)}
 const distance=(x,y,s)=>s*(x-y);
 const regime=(h,s,ratio)=>ratio>=2?'高波动':h.adx<20?'震荡':h.s===s?'顺小时趋势':h.s===-s?'逆小时趋势':'过渡';
 function extract(xs,i,s,limit,h,venue){
  const origin=xs[i],bar=xs[i+1],at=bar?.t+F;
  valid((venue==='bn'||venue==='okx')&&Math.abs(s)===1&&i>=48&&h?.t===Math.floor(at/H)*H&&
   Number.isFinite(h.adx)&&h.adx>=0&&h.adx<=100&&[-1,0,1].includes(h.s),'V17 小时收盘未对齐');
  const unit=distance(origin.c,limit,s);valid(unit>0&&limit>0&&Number.isFinite(unit));
  let vol=0,amt=0,vol12=0,amt12=0,ranges=0,hi=-Infinity,lo=Infinity,flow=0;
  for(let j=i-47;j<=i+1;j++){
   const b=xs[j];valid(b.t===origin.t+(j-i)*F&&[b.o,b.h,b.l,b.c,b.q,b.v,b.index,b.mark].every(x=>Number.isFinite(x)&&x>0)&&b.h>=Math.max(b.o,b.c)&&b.l<=Math.min(b.o,b.c));
   if(venue==='bn'&&j>=i-1){
    valid(Number.isFinite(b.ofi)&&Math.abs(b.ofi)<=1,'V17 主动量未核验');
    flow+=b.ofi*b.v
   }
   if(j>i)continue;
   vol+=b.v;amt+=b.q;ranges+=Math.max(b.h,xs[j-1].c)-Math.min(b.l,xs[j-1].c);
   if(j>=i-11){vol12+=b.v;amt12+=b.q;hi=Math.max(hi,b.h);lo=Math.min(lo,b.l)}
  }
  const rvol=bar.rvol,span=bar.h-bar.l;
  valid(ranges>0&&vol>0&&Number.isFinite(rvol)&&rvol>0);
  const signed=(x,y)=>distance(x,y,s)/unit;
  const move=signed(bar.c,origin.c),shock=48*span/ranges,position=span?s*(2*bar.c-bar.h-bar.l)/span:0;
  const pull=signed(s>0?bar.l:bar.h,origin.c),bounce=move-pull;
  const prev=signed(origin.c,xs[i-1].c),impulse=signed(origin.c,xs[i-3].c);
  const basis=s*1e4*Math.log(bar.c/bar.index),dev=s*1e4*Math.log(bar.c/bar.mark);
  const imbalance=venue==='bn'?flow/(bar.v+origin.v+xs[i-1].v):null;
  const vwap=amt12/vol12,minor=bar.q/bar.v;
  const vector=[move,Math.abs(move),Math.min(move,0),pull,bounce,position,shock,Math.log(rvol),Math.log(48*bar.v/vol),
   move*Math.log(rvol),signed(bar.c,minor),signed(bar.c,vwap),signed(bar.c,amt/vol),signed(bar.c,s>0?lo:hi),
   prev,impulse,signed(origin.c,xs[i-12].c),signed(origin.c,xs[i-48].c),s*h.s,h.adx/50,s*(h.plus-h.minus)/50,
   basis,dev,basis-s*1e4*Math.log(origin.c/origin.index),signed(bar.index,origin.index),Math.log(unit/origin.c*1e4)];
  if(venue==='bn')vector.push(s*bar.ofi,s*imbalance,bar.ofi*s*move);
  valid(vector.every(Number.isFinite));
  return {vector:vector.map(z=>Math.max(-5,Math.min(5,z))),move,shock,position,imbalance,vwap,rvol,environment:regime(h,s,shock),
   t:origin.t+F,s,at,due:origin.t+7*F,price:origin.c,reference:bar.c,limit}
 }
 function decide(f,model){
  const score=head=>{
   valid(head.w.length===f.vector.length,'V17 模型维度不符');
   const x=head.w.reduce((u,w,i)=>u+w*f.vector[i],head.b);
   valid(Number.isFinite(x),'V17 分数异常');return x
  };
  const dir=score(model.direction),danger=score(model.failure)-model.riskBase;
  const invalid=distance(f.reference,f.limit,f.s)<=0;
  // Risk score is excess log odds relative to that venue's training set.
  const risk=danger>=.32,pass=!invalid&&dir>0;
  const shape=invalid?'已失效':dir<=0?'方向未通过':f.move<0?'回调后原方向获支持':'延续获支持';
  return {dir,danger,risk,pass,shape,invalid}
 }
 function scan(xs,hs,rows,model,venue){
  valid(model.venue===venue&&model.version==='17.1','V17 行情来源不符');
  const end=xs.at(-1).t+F;
  const byHour=trends(hs,hs.length);
  return rows.map(r=>{
   const i=(r.t-F-xs[0].t)/F,s=r.s;
   valid(Number.isInteger(i)&&xs[i]?.c===r.price&&r.due===r.t+6*F,'V17 触发时间不符');
   if(i+1===xs.length)return {...r,phase:'等待复核',at:r.t+F,active:false,pass:false};
   const at=r.t+F;
   const f=extract(xs,i,s,r.limit,byHour.get(Math.floor(at/H)*H),venue);
   const {vector,...view}=f,d=decide(f,model);
   const bars=xs.slice(i+1,i+7);
   const lost=bars.find(b=>distance(b.c,r.limit,s)<=0);
   const finish=bars[5]?.c;
   valid(end<r.due||Number.isFinite(finish),'V17 到期价缺失');
   return {...view,...d,lost:lost?lost.t+F:null,finish,
    active:d.pass&&!lost&&end<r.due,phase:lost?'已失效':end>=r.due?'已到期':d.pass?'已确认':'观望'}
  })
 }
 return {extract,decide,scan}
})();
