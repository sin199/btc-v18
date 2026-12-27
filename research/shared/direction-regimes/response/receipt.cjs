'use strict';

const {check, rows, csv, unique, key, month, panels, windows, group, total, side} = require('./base.cjs');
const {generate, percentile} = require('./paired.cjs');
const {coverage} = require('./grade.cjs');

function value(q, sign, how) {
  const a = how==='first' ? 'entry' : sign===1 ? 'start_buy' : 'start_sell';
  const b = how==='first' ? 'end' : sign===1 ? 'finish_sell' : 'finish_buy';
  const x = q[a], y = q[b];
  const t = q.t+q.lag*1000;
  for (const [k,at] of [[a,t],[b,t+1800000]]) {
    const wait=q[k+'_ms']-at;
    check(q[k] ? wait>=0 && wait<10000 : q[k+'_ms']===0,'ten-second quote policy');
  }
  if (!(x>0 && y>0 && Number.isFinite(q.funding_usdt))) return {ok:0,right:0,net:0,stress:0};
  const gross = sign*(y-x)*10000/x;
  const fee = sign*q.funding_usdt*1000000/x;
  const grossAfter = gross-fee;
  return {ok:1,right:+(sign*(y-x)>0),net:grossAfter-7*(1+y/x),stress:grossAfter-15*(1+y/x)};
}

function record(g) {
  const n=g.length;
  const changed=total(g,x=>x.O!==x.F);
  const saved=total(g,x=>x.f.right>x.o.right);
  const broke=total(g,x=>x.f.right<x.o.right);
  const unresolved=changed-saved-broke;
  const delta=saved-broke;
  const correctO=total(g,x=>x.o.right);
  const correctF=total(g,x=>x.f.right);
  const pricedO=total(g,x=>x.o.ok), pricedF=total(g,x=>x.f.ok);
  const mean=(m,k,denom)=>denom?total(g,x=>x[m][k])/denom:'';
  check(delta===correctF-correctO && unresolved>=0,'paired interventions');
  return {n,changed,saved,broke,unresolved,delta,correctO,correctF,pricedO,pricedF,
          netO:mean('o','net',pricedO),netF:mean('f','net',pricedF),
          stressO:mean('o','stress',pricedO),stressF:mean('f','stress',pricedF)};
}

function concentration(list) {
  const m=[...group(list,a=>month(a.t)).values()].map(record);
  const b=[...group(list,a=>a.block).values()].map(record);
  const tiles=[...group(list.filter(a=>a.O!==a.F), a=>a.block+a.eight).values()];
  const overall=record(list);
  check(m.length===30 && b.length===5,'calendar');
  const dice=generate(), scores=[];
  for(let trial=0;trial<20000;trial++) {
    let n=0, diff=0;
    for (let i=0;i<30;i++) {
      const x=m[dice(30)];
      n+=x.n;
      diff+=x.delta;
    }
    scores.push(diff/n);
  }
  scores.sort((a,b)=>a-b);
  const sign = (x,k) => total(x,v=>Math.sign(v.delta)===k);
  return {n:list.length,delta:overall.delta,months_changed:total(m,x=>x.changed>0),
          months_up:sign(m,1),months_down:sign(m,-1),months_tied:sign(m,0),
          blocks_changed:total(b,x=>x.changed>0),tile_count:tiles.length,
          largest_tile:Math.max(0,...tiles.map(t=>t.length)),
          drop_month_min:Math.min(...m.map(v=>overall.delta-v.delta)),
          drop_month_max:Math.max(...m.map(v=>overall.delta-v.delta)),
          drop_block_min:Math.min(...b.map(v=>overall.delta-v.delta)),
          drop_block_max:Math.max(...b.map(v=>overall.delta-v.delta)),
          low:percentile(scores,.00625),high:percentile(scores,.99375)};
}

function receipt(input, locked) {
  const list=rows(locked['votes.csv']);
  const data=[], byBlock=[], byCell=[], effect=[], wave=[];
  const market=rows(input(3));
  for (const panel of panels) {
    const quotes=unique(rows(input(panel==='H'?5:4)),q=>key(q.t,q.lag));
    const scenarios=panel==='H'?[150,180,330,360]:[180,210,360,390];
    for (const window of windows) {
      const sample=list.filter(r=>r.panel===panel && r.window===window);
      const waves=market.filter(w=>w.window===window);
      for (const lag of scenarios) {
        for (const how of ['first','aggressor']) {
          const matched=sample.map(a=>{
            const q=quotes.get(key(a.t,lag));
            check(q && q.t===a.t,'receipt clock');
            return {...a,o:value(q,a.O,how),f:value(q,a.F,how)};
          });
          const code={panel,window,lag,how};
          for(const d of [0,1,-1]) {
            const g=matched.filter(a=>!d||a.O===d);
            data.push({...code,from:side(d),...record(g)});
          }
          if (how==='first' && (lag===180 || lag===360)) {
            for (const [block,subset] of group(matched,a=>a.block)) {
              for (const d of [0,1,-1]) {
                const g=subset.filter(a=>!d||a.O===d);
                byBlock.push({panel,window,block,lag,from:side(d),...record(g)});
              }
              for (const [pattern,g] of group(subset.filter(r=>r.O!==r.F),a=>a.eight))
                byCell.push({panel,window,block,pattern,lag,from:side(g[0].O),...record(g)});
            }
            if(window==='primary') effect.push({panel,lag,...concentration(matched)});
          }
        }
        for (const rule of ['O','F'])
          wave.push(...coverage(sample,rule,lag,waves,{panel,window}));
      }
    }
  }
  return {'latency.csv':csv(data),'blocks.csv':csv(byBlock),'changes.csv':csv(byCell),
          'concentration.csv':csv(effect),'waves.csv':csv(wave)};
}

module.exports={receipt,value};
