'use strict';

const {rows,csv,check,unique,key,edges,group,windows,total,month}=require('../response/base.cjs');
const {summarize,assess,coverage}=require('../response/grade.cjs');
const {value}=require('../response/receipt.cjs');
const {basic,pairs,decide}=require('./pairs.cjs');

function assemble(input,lock) {
  const meta=unique(rows(lock['features.csv']),a=>a.t);
  const q=unique(rows(input(5)),r=>key(r.t,r.lag));
  const result=rows(lock['votes.csv']).map(row=>{
    const old=meta.get(row.t);
    check(old && row.O===old.O && row.R===old.R && old.block===row.block && old.window===row.window,'lock');
    const a={...old,...row};
    for (const lag of [120,150,180,300,330,360]) {
      const p=q.get(key(row.t,lag));
      check(p && p.lag===lag,'receipt');
      if (lag===180 || lag===360) check(p.full===1 && p.valid===1 &&
        p.entry>0 && p.end>0 && Number.isFinite(p.carry_bp),'primary receipts');
      a[lag]=p;
    }
    return a;
  });
  check(result.length===737 && meta.size===737 &&
    result.every((v,i)=>!i || v.t>=result[i-1].t+3600000),'unique H');
  return result;
}

function stress(g,lag,method,how) {
  const marks=g.map(a=>value(a[lag],a[method],how));
  const old=g.map(a=>value(a[lag],a.O,how));
  const n=g.length, priced=total(marks,z=>z.ok);
  const saved=total(marks,(z)=>z.right)-total(old,z=>z.right);
  const mean=k=>priced?total(marks,z=>z[k])/priced:'';
  const early=g.filter(a=>a[lag].full && assess(a[method],a[lag]).early).length;
  return {lag,method,how,n,priced,right:total(marks,z=>z.right),
          delta:saved,net_bp:mean('net'),stress_bp:mean('stress'),
          pre:how==='first'?total(g,a=>a[lag].pre_sec>=0):'',early:how==='first'?early:''};
}

function delay(g,from,to) {
  const n=g.length;
  let old=0,still=0,now=0,won=0,lost=0,between=0,prior=0,originalHit=0;
  let sum=0, priced=0,latest=0;
  for (const a of g) {
    const q=a[from],p=a[to];
    const u=value(q,a.O,'first'),v=value(p,a.O,'first'),b=value(p,a.B,'first');
    old+=u.right;
    still+=v.right;
    now+=b.right;
    won+=+(v.right>u.right);
    lost+=+(v.right<u.right);
    prior+=+(q.pre_sec>=0);
    if (p.pre_sec>=from && p.pre_sec<to) between++;
    if (q.full && q.hit_sec>=0 && q.hit_sec<to-from && q.side===a.O) originalHit++;
    latest+=+(p.pre_sec>=0);
    if (u.ok && v.ok) {
      sum+=10000*a.O*(p.entry-q.entry)/q.entry;
      priced++;
    }
  }
  check(prior+between===latest && still-old===won-lost,'waiting decomposition');
  return {from,to,n,old,still,now,won,lost,wait:still-old,correction:now-still,
          total:now-old,prior,between,latest,originalHit,priced,
          mean_move_during_wait_bp:priced?sum/priced:''};
}

function grade(read,locked) {
  const all=assemble(read,locked), waves=rows(read(3));
  const summary=[],calendar=[],block=[],controls=[],receipt=[],wait=[],recall=[],ledger=[];
  for (const window of windows) {
    const g=all.filter(a=>a.window===window);
    const market=waves.filter(w=>w.window===window).sort((a,b)=>a.touch-b.touch);
    check(market.length===(window==='primary'?13418:2479),'wave clock');
    for(const lag of [180,360]) {
      wait.push({window,...delay(g,lag-60,lag)});
      for(const m of basic) controls.push({window,lag,model:m,n:g.length,
        flat:total(g,x=>!x[m]),right:total(g,x=>x[m]*(x[lag].end-x[lag].entry)>0)});
      for(const m of ['O','B','A','Q','N','D','strict','R']) {
        const parts={all:g,long:g.filter(a=>a[m]===1),short:g.filter(a=>a[m]===-1),
          from_long:g.filter(a=>a.O===1),from_short:g.filter(a=>a.O===-1),
          warm:g.filter(a=>a.block>edges[0]),changed:g.filter(a=>a.O!==a[m]),
          clean:g.filter(a=>a.complete),jump:g.filter(a=>!a.complete),
          pressure_fails:g.filter(a=>a.R!==a.O)};
        for(const [name,sub] of Object.entries(parts))
          summary.push(summarize(sub,m,lag,{window,group:name}));
        for(const [time,sub] of group(g,a=>a.block))
          block.push(summarize(sub,m,lag,{window,block:time}));
        if(['O','B'].includes(m))
          for(const [time,sub] of group(g,a=>month(a.t)))
            calendar.push(summarize(sub,m,lag,{window,month:time}));
      }
      for(const a of g) {
        const p=a[lag],s=assess(a.B,p);
        ledger.push({window,t:a.t,lag,O:a.O,B:a.B,entry:p.entry,end:p.end,
          pre_sec:p.pre_sec,hit_sec:p.hit_sec,first:p.side,correct:+s.right,early:+s.early,
          funding_bp:s.funding,net_bp:s.net,stress_bp:s.stress});
      }
    }
    for (const lag of [120,150,180,300,330,360]) {
      for (const m of [120,300].includes(lag)?['O']:['O','B']) {
        for (const how of ['first','aggressor'])
          receipt.push({window,...stress(g,lag,m,how)});
        recall.push(...coverage(g,m,lag,market,{window}));
      }
    }
  }
  const paired=pairs(all.filter(a=>a.window==='primary'));
  const out={'decision.json':decide(summary,paired)};
  for (const [k,v] of Object.entries({summary,calendar,block,controls,receipt,wait,recall,ledger,paired}))
    out[k+'.csv']=csv(v);
  return out;
}
module.exports={grade,assemble};
