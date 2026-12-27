'use strict';

const {group, check, simple, total, csv, month} = require('./base.cjs');

function generate(seed = 27122618) {
  let x = seed >>> 0;
  return n => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return Math.floor((x >>> 0) * n / 4294967296);
  };
}

function percentile(ascending, p) {
  const v = (ascending.length-1)*p;
  const a = Math.floor(v);
  return ascending[a] + (v-a)*(ascending[Math.ceil(v)]-ascending[a]);
}

function pairs(list) {
  const sample = list.filter(a=>a.window === 'primary' && a.panel === 'H');
  const monthly = [...group(sample,a=>month(a.t)).values()];
  const results = [];
  check(sample.length === 603 && monthly.length === 30, 'fixed paired months');
  const models = ['F','O','S','V',...simple], trials = 20000;
  for (const lag of [180,360]) {
    const field = lag === 180 ? 's3' : 's6';
    const byMonth = monthly.map(g => models.map(k => total(g,r=>r[k]*r[field]>0)));
    const hits = models.map((_,i)=>total(byMonth,r=>r[i]));
    const draw = generate();
    const hist = [[],[],[],[]];
    for (let i=0; i<trials; i++) {
      const row = new Int32Array(models.length);
      let n = 0;
      for (let j=0; j<30; j++) {
        const index = draw(30);
        n += monthly[index].length;
        const scores = byMonth[index];
        for (let k=0;k<row.length;k++) row[k] += scores[k];
      }
      for (let k=1; k<=4; k++) {
        const best = k===4 ? Math.max(...row.subarray(4)) : row[k];
        hist[k-1].push((row[0]-best)/n);
      }
    }
    for (let k=1; k<=4; k++) {
      const order = hist[k-1].sort((a,b)=>a-b);
      const best = k===4 ? hits.indexOf(Math.max(...hits.slice(4)),4) : k;
      results.push({lag,against:k===4?'simple':models[k],best:models[best],
                    n:sample.length,correct:hits[0],reference:hits[best],
                    delta:(hits[0]-hits[best])/sample.length,
                    low:percentile(order,.00625),high:percentile(order,.99375),level:.9875,trials});
    }
  }
  return results;
}

function decision(summary, test) {
  const x = summary.filter(r=>r.panel==='H' && r.window==='primary' && r.model==='F' &&
                            ['all','long','short'].includes(r.group));
  check(x.length === 6 && test.length === 8, 'decision');
  const tests = {
    sample:x.every(r=>r.n >= (r.group==='all' ? 600 : 100)),
    accuracy:x.every(r=>r.right*10 >= r.n*7),
    intervals:test.filter(r=>r.lag===180).every(r=>r.low>0),
    slower:test.filter(r=>r.lag===360).every(r=>r.delta>0)
  };
  return JSON.stringify({...tests,pass:Object.values(tests).every(Boolean)}, null, 2)+'\n';
}

module.exports = {generate, percentile, pairs, decision};
