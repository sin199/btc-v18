'use strict';

// All feature fields are selected explicitly. The archive also contains later outcomes.
const {parents, simple, rows, unique, check, edges} = require('../response/base.cjs');
const pins={
  0:parents[0], 3:parents[3], 5:parents[5],
  6:['tape/locked/inputs.csv','c9234379751a2444e47861e1b1de1b3e3a8e9db7bfef7a8070e1ff21277b308d'],
  7:['spot/prints/locked/inputs.csv','3661e377f8371cd6277d49ff19135af2097dab3fc5f2234d3531a6384803be80'],
  8:['tape/results/quotes.csv.gz','10b5c79e77ab66280ed549d5a59bf84d770a4a38'],
  9:['spot/features/minute.csv','9ad8077670887d2c4affcdc2b9716b33bf2f71c53ee3d6057ba9262468ee49df']
};

const clip=x=>Math.max(-1,Math.min(x,1));
const rate=(p,ref,d)=>clip(2000*d*(p-ref)/ref);
const accepted=(time,t)=>time>=t+120000 && time<t+130000;
function inputs(read) {
  const h=rows(read(0),['panel','window','block','t','orig','O',...simple])
    .filter(x=>x.panel==='H').sort((a,b)=>a.t-b.t);
  const raw=unique(rows(read(7)),x=>x.t);
  const agg=unique(rows(read(6)),x=>x.t);
  const q=unique(rows(read(5),['t','lag','start_buy','start_sell','start_buy_ms','start_sell_ms',
    'start_buy_jump','start_sell_jump']).filter(r=>r.lag===120),r=>r.t);
  const old=unique(rows(read(8),['t','lag','entry','entry_ms']).filter(r=>r.lag===120),r=>r.t);
  check(h.length===737 && h.filter(x=>x.window==='primary').length===603,'fixed H sample');
  let prior=0,previousT=0;
  return h.map(z=>{
    const {t,block,O:d,orig,window}=z;
    const x=raw.get(t), y=agg.get(t), m=q.get(t), n=old.get(t);
    const j=edges.indexOf(block);
    check(t>=block && j>=0 && t<edges[j+1] && t-previousT>=3600000,'clock');
    check(x && y && m && n && orig===x.G && orig===y.G && Math.sign(orig)===d,'alignment');
    const ok=+(x.last60>0 && x.last30>0 && x.buy30+x.sell30>0 && m.start_buy>0 &&
      m.start_sell>0 && accepted(m.start_buy_ms,t) && accepted(m.start_sell_ms,t));
    const complete=+(ok && !x.jumps && !m.start_buy_jump && !m.start_sell_jump);
    const alt=+(y.ready && y.close60>0 && y.close90>0 && y.buy30+y.sell30>0 &&
      n.entry>0 && accepted(n.entry_ms,t));
    const g=Math.min(Math.abs(orig)/5e7,1);
    const f=ok?d*(x.buy30-x.sell30)/(x.buy30+x.sell30):0;
    const v=ok?rate(x.last30,x.last60,d):0;
    const buy=ok?rate(m.start_buy,x.last30,d):0;
    const sell=ok?rate(m.start_sell,x.last30,d):0;
    const a=buy*sell>0?Math.sign(buy)*Math.min(Math.abs(buy),Math.abs(sell)):0;
    const dv=alt?rate(y.close90,y.close60,d):0;
    const df=alt?d*(y.buy30-y.sell30)/(y.buy30+y.sell30):0;
    const da=alt?rate(n.entry,y.close90,d):0;
    const wait=ok?Math.max(m.start_buy_ms,m.start_sell_ms)-t-120000:-1;
    check([g,v,f,a,dv,df,da].every(x=>Number.isFinite(x)&&Math.abs(x)<=1),'invalid feature');
    const sample={t,block,window,O:d,ok,complete,alt,wait,g,v,f,a,prior,dv,df,da,
                  R:ok && f>0 && a<0?-d:d,follow:d*Math.sign(a),fade:-d*Math.sign(a)};
    for (const k of simple) sample[k]=z[k];
    prior=a;
    previousT=t;
    return sample;
  });
}

// Future records are never exposed to the fitting function. At any block it gets
// only the earlier observations whose full maturity is at least one day old.
function history(read, data, b) {
  const allowed=data.filter(x=>x.t+2220000<=b-86400000);
  const roster=new Set(allowed.map(r=>r.t));
  const byTime=new Map();
  for (const row of rows(read(5),['t','lag','valid','entry','end','end_ms'])) {
    if(!roster.has(row.t) || (row.lag!==180 && row.lag!==360)) continue;
    check(!row.valid || (row.end_ms>=row.t+1800000+row.lag*1000 &&
      row.end_ms<row.t+1810000+row.lag*1000 && row.end_ms<b-86400000),'label maturity');
    const y=byTime.get(row.t)||{};
    check(y[row.lag]===undefined,'duplicate return');
    y[row.lag]=row.valid?Math.sign(row.end-row.entry):0;
    byTime.set(row.t,y);
  }
  return allowed.map(r=>{
    const y=byTime.get(r.t);
    const target=r.O*(y[180]+y[360])/2;
    check(Number.isFinite(target),'incomplete training pair');
    return {...r,target};
  });
}
module.exports={pins,inputs,history};
