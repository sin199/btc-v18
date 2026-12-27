'use strict';

const {check,csv,rows,edges}=require('../response/base.cjs');
const {inputs,history}=require('./source.cjs');
const {lock,fit}=require('./model.cjs');
const {cross}=require('./clock.cjs');
const {decide}=require('./pairs.cjs');

function tests(read,locked) {
  const key=rows(locked['votes.csv']);
  const q=rows(read(5)),p=rows(read(8));
  const early=rows(locked['features.csv']);
  const first=early[0].t;
  const current=q.find(z=>z.t===first && z.lag===120);
  const q2=csv(q.map(r=>({...r,entry:0,end:0,entry_ms:0,end_ms:0,hit_sec:0,pre_sec:0,
    side:0,valid:0,full:0,finish_buy:0,finish_sell:0,funding_usdt:0,
    start_buy:r.lag===120?r.start_buy:0,start_sell:r.lag===120?r.start_sell:0})));
  const p2=csv(p.map(r=>({...r,entry:r.lag===120?r.entry:0,end:0,full:0,valid:0,side:0})));
  const stripped=inputs(k=>k===5?q2:k===8?p2:read(k));
  check(csv(stripped)===locked['features.csv'],'outcome fields altered features');
  let checked=0;
  for (const b of edges.slice(0,-1)) {
    const edited=csv(q.map(z=>z.t>b-88620000 && [180,360].includes(z.lag)?
      {...z,entry:z.end,end:z.entry}:z));
    const shadow=lock(k=>k===5?edited:read(k));
    const block=key.filter(x=>x.block===b);
    check(csv(block)===csv(rows(shadow['votes.csv']).filter(x=>x.block===b)),'future label in forecast');
    checked+=block.length;
  }
  check(checked===737,'time mutation coverage');
  function modify(time) {
    const s=csv(q.map(z=>z===current?{...z,start_buy_ms:first+time}:z));
    return inputs(k=>k===5?s:read(k))[0];
  }
  check(modify(119999).ok===0 && modify(120000).ok===1 && modify(129999).ok===1 &&
    modify(130000).ok===0,'first trade boundaries');
  check(history(read,[early[0]],first+88620000).length===1 &&
    history(read,[early[0]],first+88619999).length===0,'one-day purge endpoints');
  const flat=Array.from({length:30},()=>({g:0,v:0,f:0,a:0,target:-1}));
  check(fit(flat.slice(1),'B').length===0 && Math.abs(fit(flat,'B')[0]+.56)<1e-9,'cold start and prior');
  const a={t:0,lag:120,entry:10000,entry_ms:120000,funding_usdt:0,events:0};
  const b={t:0,lag:180,end:10000,end_ms:1980000,funding_usdt:0,events:0};
  check(cross(a,b,1,'first').right===0 && cross(a,b,-1,'first').net===-14,'tie and both costs');
  let failed=false;
  try { cross(a,{...b,funding_usdt:.01},1,'first'); } catch(e) { failed=true; }
  check(failed,'settlement mismatch');
  const cuts=[180,360].flatMap(lag=>['all','long','short'].map(group=>{
    const n=group==='all'?600:300;
    return {window:'primary',model:'B',group,lag,n,right:.7*n};
  }));
  const checks=Array.from({length:10},(_,i)=>({lag:i<5?180:360,low:.01,difference:.01}));
  check(JSON.parse(decide(cuts,checks)).pass,'inclusive accuracy');
  checks[0].low=0;
  check(!JSON.parse(decide(cuts,checks)).pass,'strict superiority');
  return {time_invariant:checked,features_without_outcomes:early.length,
          observation_edges:4,purge_edges:2,cold_start:true,fees:true,gates:true};
}
module.exports={tests};
