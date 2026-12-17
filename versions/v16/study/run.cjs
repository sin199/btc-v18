const {load,xs,input,V16,H,F,D,Q,B}=require('./data.cjs'),fs=require('fs'),assert=require('node:assert/strict');
const {start,cut,hour}=input,origin=xs[0].t;
const byTime=t=>xs[(t-origin)/F];
const source=load('muse-v15.txt');
const lib=new Function(source.slice(source.indexOf('const KEY='),source.indexOf('const PATHS='))+';return {trends,tape14,MODEL,levels}')();
for(let i=20*288;i<xs.length;i++){
 let sum=0;for(let j=1;j<=20;j++)sum+=xs[i-288*j].v;
 xs[i].rvol=xs[i].v*20/sum
}
const dir=new Map(),why={};
let track=null,maxRun=0,resetAt=start;
const x=V16.run(input,r=>{
 dir.set(r.t,r.live?.s||0);
 if(r.t%B===0&&(r.a.adx<20||track!==Math.sign(r.a.c-r.a.fast))){
  maxRun=Math.max(maxRun,r.t-resetAt);resetAt=r.t
 }
 track=Math.sign(r.a.c-r.a.fast);
 if(!r.live)why[r.why]=(why[r.why]||0)+1
});
console.log('trend',x.events.length,x.last.live?.t,'maxH',maxRun/H,why);
assert.equal(input.spot.length,8760);assert.equal(xs.length,105120);
const raw=lib.tape14(xs,lib.trends(hour,hour.length),21*288,lib.MODEL);
const calls=[],v15=new Map();
for(let i=21*288;i<xs.length;i++){
 const s=raw[i].call,t=raw[i].t;
 if(!s)continue;
 const limit=lib.levels(xs[i],raw[i],.1,s).limit;
 let j=i;for(;j<Math.min(i+6,xs.length);j++){
  if((xs[j].c-limit)*s<=0)break;
  v15.set(xs[j].t+F,s)
 }
 if(t<start||i+6>=xs.length)continue;
 const trend=dir.get(t-t%Q)||0;
 calls.push({t,s,price:xs[i].c,due:t+6*F,finish:xs[i+6].c,lost:j<i+6,trend,
  align:s*trend,r:s*(xs[i+6].c-xs[i].c)*1e4/xs[i].c})
}
// Non-overlapping 24h move events with a 24h refractory period. No future info used by either engine.
const moves=[];
for(let t=start+D;t<=cut;t+=F){
 const price=byTime(t-F).c,prev=byTime(t-D-F).c;
 const pct=(price/prev-1)*100;
 if(Math.abs(pct)<3)continue;
 const s=Math.sign(pct);
 let a=0,b=0;
 for(let q=t-D;q<t;q+=F){
  if(s*(price/byTime(q-F).c-1)<.01)continue;
  if(!a&&v15.get(q)===s)a=q;
  if(!b&&dir.get(q-q%Q)===s)b=q;
 }
 moves.push({t,s,pct,prev,price,a,b,preA:v15.get(t-D)||0,preB:dir.get(t-D-t%Q)||0});
 t+=D-F
}
const fees=require('./fundingRate.json');
const feeEnd=Date.UTC(2026,11,1);
assert.equal(fees.length,(feeEnd-origin)/(8*H));
fees.forEach(([t,rate],i)=>{assert(Math.abs(t-origin-i*8*H)<60000&&Number.isFinite(rate))});
const events=x.events.map(o=>{
 const open=o.t+F,close=o.end+F;
 if(close>=cut)return {...o,open,close};
 const entry=byTime(open).o,exitSim=byTime(close).o;
 const gross=o.s*(exitSim/entry-1)*1e4,cost=10*(1+exitSim/entry);
 let funding=null;
 if(close<feeEnd){
  funding=0;
  for(const [at,rate] of fees)if(at>=open&&at<close){
   const px=byTime(at-at%F-F).mark;
   funding+=o.s*px/entry*rate*1e4
  }
 }
 return {...o,open,close,entry,exitSim,gross,cost,funding,net:gross-cost,full:funding==null?null:gross-cost-funding,stress:gross-2*cost}
});
const avg=(a,k)=>a.length?+(a.reduce((v,b)=>v+b[k],0)/a.length).toFixed(3):null;
function summarize(a,b){
 const v=calls.filter(r=>r.t>=a&&r.due<=b),z=moves.filter(r=>r.t-D>=a&&r.t<=b),tr=events.filter(r=>r.open>=a&&r.close<b);
 const summary=u=>({n:u.length,right:u.filter(r=>r.r>0).length,wrong:u.filter(r=>r.r<0).length,flat:u.filter(r=>r.r===0).length});
 const f=tr.filter(r=>r.full!=null);
 return {total:summary(v),yes:summary(v.filter(r=>r.align===1)),against:summary(v.filter(r=>r.align===-1)),
  left:summary(v.filter(r=>r.align!==-1)),move:[z.length,z.filter(r=>r.a).length,z.filter(r=>r.b).length,z.filter(r=>r.a||r.b).length],
  early:z.filter(r=>r.b&&(!r.a||r.b<r.a)).length,
  pre:['preA','preB'].map(k=>({same:z.filter(r=>r[k]===r.s).length,opp:z.filter(r=>r[k]===-r.s).length})),
  trades:tr.length,long:tr.filter(r=>r.s===1).length,extended:tr.filter(r=>r.days===10).length,
  correct:tr.filter(r=>r.gross>0).length,netPlus:tr.filter(r=>r.net>0).length,gross:avg(tr,'gross'),net:avg(tr,'net'),stress:avg(tr,'stress'),feesN:f.length,full:avg(f,'full')}
}
const stats={dailyReady:summarize(origin+200*D,cut),all:summarize(start,cut),last90:summarize(cut-90*D,cut)};
console.log(JSON.stringify(stats,null,1));
fs.writeFileSync('study.json',JSON.stringify({start,cut,origin,events,calls,moves,stats,pending:x.last.live,why}))
