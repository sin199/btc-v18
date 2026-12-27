'use strict';

// Small cases with known answers, including leakage across a training boundary.
const {check,rows,csv,edges,horizon,gap} = require('./base.cjs');
const {inputs,build,knownMoves} = require('./lock.cjs');
const {integerOpt} = require('./audit.cjs');
const {limit} = require('./bounds.cjs');
const {value} = require('./receipt.cjs');
const {assess,coverage} = require('./grade.cjs');
const {decision} = require('./paired.cjs');

function enumerate(cells) {
  let n=0, m3=0, m6=0, joint=0;
  for (const a of cells) n+=a[0];
  for (let mask=0;mask<2**cells.length;++mask) {
    let fast=0, slow=0;
    for (const [i,[size,a,b]] of cells.entries()) {
      const up=mask&(1<<i);
      fast+=up?a:size-a;
      slow+=up?b:size-b;
    }
    m3=Math.max(m3,fast);
    m6=Math.max(m6,slow);
    joint=Math.max(joint,Math.min(fast,slow));
  }
  return {n,m3,m6,joint};
}

function test(read,locked) {
  const cases=[];
  for (let size=1;size<=4;size++)
    for (let i=0;i<=size;i++)
      for (let j=0;j<=size;j++) cases.push([size,i,j]);
  function same(c) {
    const target=JSON.stringify(enumerate(c));
    for (const solve of [limit,integerOpt])
      check(JSON.stringify(solve(c))===target,'joint optimization');
  }
  for (const a of cases) for (const b of cases) same([a,b]);
  let s=14251;
  for(let r=0;r<128;r++) {
    const list=[];
    for (let i=0;i<8;i++) {
      s=s*16807%2147483647;
      list.push(cases[s%cases.length]);
    }
    same(list);
  }
  check(limit([[5,5,0]]).joint===0,'separate optima unreachable together');
  const tags=inputs(read), history=knownMoves(read);
  const past=rows(locked['votes.csv']);
  let unaffected=0;
  for (const b of edges.slice(0,-1)) {
    const permitted=a=>a.t+horizon<=b-gap;
    const shadow=build(tags,a=>permitted(a)?history(a):-history(a));
    const subset=z=>z.filter(v=>v.block===b);
    const real=subset(past);
    check(csv(subset(rows(shadow['votes.csv'])))===csv(real),'future price leaked');
    unaffected+=real.length;
  }
  check(unaffected===1720,'all held-out times');
  // In the first block two past mistakes leave the prior tied. A third reverses it.
  const dummy={...tags[0],block:edges[0],panel:'H'};
  const stop=edges[1]-gap-horizon;
  for(const off of [0,1]) {
    const mock=[...[-2,-1,0].map(k=>({...dummy,t:stop+3600000*k+off})),
                {...dummy,t:edges[1],block:edges[1]}];
    const action=rows(build(mock,()=>-1)['votes.csv']).at(-1);
    check(action.F===(off?dummy.O:-dummy.O),'inclusive purge boundary or prior');
  }
  const q={t:0,lag:180,entry:100000,end:101000,entry_ms:180000,end_ms:1989999,
           start_sell:100000,finish_buy:101000,start_sell_ms:180100,finish_buy_ms:1981000,
           funding_usdt:0.25,carry_bp:2.5,side:1,pre_sec:-1,hit_sec:300};
  const buy=value(q,1,'first'),sell=value(q,-1,'aggressor');
  check(buy.right===1 && sell.right===0 && Math.abs(buy.net-83.43)<1e-10 &&
        Math.abs(sell.net+111.57)<1e-10,'funding or fee side');
  check(!value({...q,end:q.entry},1,'first').right,'tie');
  check(!value({...q,start_sell:0,start_sell_ms:0},-1,'aggressor').ok,'unpriced side');
  let failed=false;
  try { value({...q,entry_ms:190000},1,'first'); } catch (_) {failed=true;}
  check(failed,'ten second boundary');
  check(assess(1,q).early && !assess(1,{...q,hit_sec:299}).early &&
        !assess(1,{...q,pre_sec:0}).early && !assess(1,{...q,hit_sec:1800}).early,'first touch');
  const hits=coverage([{t:0,F:1}],'F',180,
    [299,300,1799,1800,1801].map(x=>({touch:(x+180)*1000,side:1})),{}).filter(x=>x.side==='all');
  check(hits[0].hit===3 && hits[1].hit===2,'wave boundaries');
  const gates=[180,360].flatMap(lag=>['all','long','short'].map(group=>{
    const n=group==='all'?600:300;
    return {panel:'H',window:'primary',group,model:'F',lag,n,right:n*7/10};
  }));
  const comparisons=Array.from({length:8},(_,i)=>({lag:i<4?180:360,low:.01,delta:.01}));
  check(JSON.parse(decision(gates,comparisons)).pass,'inclusive thresholds');
  gates.at(-1).right--;
  check(!JSON.parse(decision(gates,comparisons)).pass,'short gate');
  return {exhaustive_pairs:cases.length**2,exhaustive_octets:128,
          unchanged_after_mutation:unaffected,edge_cases:'pass'};
}
module.exports={test};
