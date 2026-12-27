'use strict';

const {rows,check} = require('./base.cjs');
const {rebuild,limits,recount,waves,equal,compare} = require('./audit.cjs');

function draws() {
  // Reproduce the registered xorshift32 with exact integer shifts.
  let state=27122618n;
  const mask=(1n<<32n)-1n;
  const weights=[];
  for (let t=0;t<20000;t++) {
    const freq=new Uint8Array(30);
    for (let j=0;j<30;j++) {
      state ^= (state<<13n) & mask;
      state ^= state>>17n;
      state ^= (state<<5n) & mask;
      const id=Number(30n*state>>32n);
      freq[id]++;
    }
    weights.push(freq);
  }
  return weights;
}

function intervals(data, files) {
  const sample=data.filter(a=>a.panel==='H' && a.window==='primary');
  const month=[...new Set(sample.map(a=>a.mm))].sort();
  const cohorts=month.map(m=>sample.filter(a=>a.mm===m));
  check(cohorts.length===30 && sample.length===603,'paired sample');
  const names=['F','O','S','V','long','short','move15','reverse15','move1','reverse1'];
  const records=rows(files['checks.csv']);
  const bootstrap=draws();
  const weights=[new Uint8Array(30).fill(1), ...bootstrap];
  const bounds=(a,num)=>{
    const z=(a.length-1)*num;
    const lo=Math.trunc(z/160);
    return ((160-z%160)*a[lo]+z%160*a[lo+1])/160;
  };
  for (const [i,lag] of [[0,180],[1,360]]) {
    const cols=[cohorts.map(g=>g.length), ...names.map(m=>cohorts.map(g=>g.filter(a=>a[m]===a.y[i]).length))];
    const counts=weights.map(w=>cols.map(col=>{
      let v=0;
      for (let j=0;j<30;j++) v+=col[j]*w[j];
      return v;
    }));
    const [whole,...trials]=counts;
    for (const rival of ['O','S','V','simple']) {
      const p=records.find(r=>r.lag===lag && r.against===rival);
      const best=v=>rival==='simple' ? Math.max(...v.slice(5)) : v[names.indexOf(rival)+1];
      const scores=trials.map(v=>(v[1]-best(v))/v[0]).sort((a,b)=>a-b);
      const name=rival==='simple' ? names[whole.indexOf(best(whole),5)-1] : rival;
      compare(p,{n:whole[0],best:name,correct:whole[1],reference:best(whole),level:.9875,
                 delta:(whole[1]-best(whole))/whole[0],trials:20000,low:bounds(scores,1),high:bounds(scores,159)});
    }
  }
  const groups=[];
  for (const d of [-1,0,1]) {
    const a=sample.filter(v=>!d || v.F===d);
    groups.push({n:a.length,min:d?100:600,need:Math.floor((7*a.length+9)/10),
                 hits:[0,1].map(i=>a.filter(r=>r.y[i]===r.F).length)});
  }
  check(records.length===8,'pairs');
  const score=JSON.parse(files['decision.json']);
  const conditions={sample:groups.every(g=>g.n>=g.min),
    accuracy:groups.every(g=>Math.min(...g.hits)>=g.need),
    intervals:Math.min(...records.filter(p=>p.lag===180).map(p=>p.low))>0,
    slower:Math.min(...records.filter(p=>p.lag===360).map(p=>p.delta))>0};
  compare(score,conditions);
  equal(score.pass,Object.values(conditions).every(Boolean),'overall conclusion');
  return score;
}

function audit(input, locked, files) {
  const alerts = rebuild(input,locked);
  limits(alerts,files['bounds.csv']);
  recount(alerts,files);
  waves(alerts,input,files['coverage.csv']);
  const decision=intervals(alerts, files);
  const result={decisions:alerts.length,training_blocks:12,price_pairs:2*alerts.length,
    joint_integer_optima:8,summary_rows:256,monthly_rows:576,control_rows:48,
    wave_rows:192,resamples:20000,paired_intervals:8,decision};
  return JSON.stringify(result,null,2)+'\n';
}

module.exports = {draws, intervals, audit};
