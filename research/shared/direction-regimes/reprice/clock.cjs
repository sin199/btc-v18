'use strict';

const {check,rows,csv,unique,key,group,month,total,windows,side}=require('../response/base.cjs');
const {generate,percentile}=require('../response/paired.cjs');

function cross(start,finish,d,how) {
  const left=how==='first'?'entry':d>0?'start_buy':'start_sell';
  const right=how==='first'?'end':d>0?'finish_sell':'finish_buy';
  check(start.t===finish.t && start.events===finish.events &&
    start.funding_usdt===finish.funding_usdt && Number.isFinite(start.funding_usdt),'settlement crossing');
  const entry=start[left],end=finish[right];
  for(const [q,k,add] of [[start,left,0],[finish,right,1800]]) {
    const ms=q[k+'_ms']-q.t-1000*(q.lag+add);
    check(q[k]>0 && ms>=0 && ms<10000,'incomplete archived price');
  }
  const afterFunding=d*(end-entry-100*start.funding_usdt)*10000/entry;
  return {right:+(d*(end-entry)>0),net:afterFunding-7*(1+end/entry),
          stress:afterFunding-15*(1+end/entry)};
}

const labels=['EE','LE','EL','LL','BE','BL'];
function cell(z,e,l,how) {
  const o=(x,y)=>cross(x,y,z.O,how), b=y=>cross(l,y,z.B,how);
  return {t:z.t,O:z.O,EE:o(e,e),LE:o(l,e),EL:o(e,l),LL:o(l,l),BE:b(e),BL:b(l)};
}
function diffs(x) {
  const entry=(x.LE-x.EE+x.LL-x.EL)/2;
  return {entry,exit:x.LL-x.EE-entry,modelE:x.BE-x.LE,modelL:x.BL-x.LL};
}
function collect(g) {
  const row={n:g.length};
  for(const name of labels) {
    row[name]=total(g,a=>a[name].right);
    for(const k of ['net','stress']) row[name+'_'+k]=total(g,a=>a[name][k])/row.n;
  }
  const entryEarly=row.LE-row.EE, entryLate=row.LL-row.EL;
  const exitEarly=row.EL-row.EE, exitLate=row.LL-row.LE;
  const flags={};
  for(const [u,v] of [['EE','LE'],['EL','LL'],['LE','BE'],['LL','BL']]) {
    flags[u+'_'+v+'_gain']=total(g,a=>a[u].right<a[v].right);
    flags[u+'_'+v+'_loss']=total(g,a=>a[u].right>a[v].right);
  }
  const terms=diffs(row);
  check(terms.exit*2===exitEarly+exitLate,'clock decomposition');
  return {...row,entryEarly,entryLate,exitEarly,exitLate,...terms,...flags};
}

function interval(g) {
  const parts=[...group(g,a=>month(a.t)).values()].map(collect);
  check(parts.length===30,'main months');
  const rng=generate(27122619);
  const names=['entry','exit','modelE','modelL'];
  const values=names.map(()=>[]),obs=collect(g);
  for(let k=0;k<20000;k++) {
    const sums=[0,0,0,0];
    let n=0;
    for(let i=0;i<30;i++) {
      const p=parts[rng(30)];
      n+=p.n;
      for(let j=0;j<4;j++) sums[j]+=p[names[j]];
    }
    for(let j=0;j<4;j++) values[j].push(sums[j]/n);
  }
  return names.map((name,i)=>{
    const sorted=values[i].sort((a,b)=>a-b);
    return {name,observed:obs[name]/obs.n,low:percentile(sorted,.005),high:percentile(sorted,.995)};
  });
}

function clock(read,locked) {
  const quotes=unique(rows(read(5)),z=>key(z.t,z.lag));
  const calls=rows(locked['votes.csv']);
  const summary=[],paired=[],detail=[];
  for (const window of windows) {
    const g=calls.filter(z=>z.window===window);
    for(const from of [120,300]) for (const how of ['first','aggressor']) {
      const to=from+60;
      const crossed=g.map(z=>cell(z,quotes.get(key(z.t,from)),quotes.get(key(z.t,to)),how));
      for (const d of [0,1,-1]) {
        const subset=crossed.filter(a=>!d || a.O===d);
        summary.push({window,from,to,how,original:side(d),...collect(subset)});
      }
      if (how==='first' && window==='primary')
        for (const r of interval(crossed)) paired.push({from,to,...r});
      for (const row of crossed) {
        const marks=Object.fromEntries(labels.map(k=>[k,row[k].right]));
        detail.push({window,t:row.t,from,to,how,O:row.O,...marks,...diffs(marks)});
      }
    }
  }
  return {'crossed.csv':csv(summary),'contributions.csv':csv(paired),'matched.csv':csv(detail)};
}
module.exports={clock,cross};
