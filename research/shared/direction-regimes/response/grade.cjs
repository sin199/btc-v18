'use strict';

const {rows, csv, check, unique, key, group, total, month, side, simple,
       lags, windows, panels, edges} = require('./base.cjs');
const {pairs, decision} = require('./paired.cjs');
const {report} = require('./bounds.cjs');

const methods = ['O','F','S','V'];
const fields = ['t','lag','entry','end','entry_ms','end_ms','valid','full','pre_sec',
                'hit_sec','side','events','carry_bp'];

function observations(read, votes) {
  const times = unique(votes, r=>r.t);
  for (const [panel, index] of [['H',5], ['P',4]]) {
    for (const q of rows(read(index),fields)) {
      if (!times.has(q.t) || !lags.includes(q.lag)) continue;
      const v = times.get(q.t);
      const start = q.t+q.lag*1000;
      check(panel===v.panel && !v[q.lag], 'duplicate or mismatched arrival');
      check(q.valid===1 && q.full===1 && q.entry>0 && q.end>0 && Number.isFinite(q.carry_bp),
            'requires this complete historical tape');
      check(q.entry_ms>=start && q.entry_ms<start+10000 &&
            q.end_ms>=start+1800000 && q.end_ms<start+1810000, 'price timestamp');
      v[q.lag] = q;
      v[q.lag===180?'s3':'s6'] = Math.sign(q.end-q.entry);
    }
  }
  check(votes.length===1720 && votes.every(v=>v[180] && v[360]), 'complete paired observations');
  return votes;
}

function assess(d, q) {
  const right = d*(q.end-q.entry) > 0;
  const first = d*q.side>0 && q.hit_sec>=0;
  const early = right && first && q.hit_sec>=300 && q.hit_sec<1800 && q.pre_sec<0;
  const gross = d*(q.end-q.entry)*10000/q.entry;
  const funding = d*q.carry_bp;
  const ratio = 1+q.end/q.entry;
  return {right, first, early, gross, funding, net:gross-funding-7*ratio,
          stress:gross-funding-15*ratio};
}

function summarize(g, model, lag, code) {
  const lag2 = 540-lag;
  const chosen = g.map(r=>assess(r[model],r[lag]));
  const other = g.map(r=>assess(r[model],r[lag2]));
  const right = total(chosen,r=>r.right);
  const initial = total(g,r=>r.O*(r[lag].end-r[lag].entry)>0);
  const flips = g.filter(r=>r.O!==r[model]);
  const saved = total(flips,r=>assess(r[model],r[lag]).right);
  const broke = total(flips,r=>assess(r.O,r[lag]).right);
  check(right-initial === saved-broke, 'correction balance');
  const n = g.length;
  const avg = f => n ? total(chosen,r=>r[f])/n : '';
  let both=0, lead=0;
  for (let i=0;i<n;i++) {
    if (chosen[i].right && other[i].right) both++;
    if (chosen[i].early && other[i].early) lead++;
  }
  return {...code,model,lag,n,initial,right,rate:n?right/n:'',longs:total(g,r=>r[model]===1),
          flips:flips.length,saved,broke,delta:saved-broke,
          first:total(chosen,r=>r.first),early:total(chosen,r=>r.early),both,both_early:lead,
          funded:total(g,r=>r[lag].events),positive:total(chosen,r=>r.net>0),
          gross_bp:avg('gross'),funding_bp:avg('funding'),net_bp:avg('net'),stress_bp:avg('stress')};
}

function coverage(g, method, lag, waves, meta) {
  // A one-hour cooldown makes these arrival windows disjoint.
  const result = [];
  for (const edge of [0,59]) {
    const counts = {long:[0,0,0],short:[0,0,0],all:[0,0,0]};
    let j=0;
    for (const w of waves) {
      const touch = w.touch + edge*1000;
      while (j<g.length && g[j].t+lag*1000<touch-1800000) j++;
      const d = j<g.length && g[j].t+lag*1000<=touch-300000 ? g[j][method] : 0;
      const i = !d ? 2 : d===w.side ? 0 : 1;
      counts[side(w.side)][i]++;
      counts.all[i]++;
    }
    for (const [dir,[hit,wrong,missing]] of Object.entries(counts))
      result.push({...meta,model:method,lag,edge,side:dir,waves:hit+wrong+missing,hit,wrong,missing});
  }
  return result;
}

function grade(read, locked) {
  const alerts = observations(read,rows(locked['votes.csv'])).sort((a,b)=>a.t-b.t);
  const allWaves = rows(read(3));
  const summary = [], monthly = [], recall = [], controls = [], detail = [];
  for (const window of windows) {
    const waves = allWaves.filter(w=>w.window===window).sort((a,b)=>a.touch-b.touch);
    check(waves.length===(window==='primary'?13418:2479), 'market denominator');
    for (const panel of panels) {
      const g = alerts.filter(a=>a.panel===panel && a.window===window);
      check(g.every((v,i)=>i===0 || v.t>=g[i-1].t+3600000), 'overlap');
      const meta={panel,window};
      for (const lag of lags) {
        for (const ctl of simple)
          controls.push({...meta,model:ctl,lag,n:g.length,abstain:total(g,x=>x[ctl]===0),
                         right:total(g,x=>x[ctl]*(x[lag].end-x[lag].entry)>0)});
        for (const model of methods) {
          const cuts = {
            all:g, long:g.filter(a=>a[model]===1), short:g.filter(a=>a[model]===-1),
            from_long:g.filter(a=>a.O===1), from_short:g.filter(a=>a.O===-1),
            warm:g.filter(a=>a.block>edges[0]),
            seen:g.filter(a=>a.train8>0), unseen:g.filter(a=>a.train8===0)
          };
          for (const [label,part] of Object.entries(cuts))
            summary.push(summarize(part, model, lag, {...meta,group:label}));
          for (const [m,part] of group(g, a=>month(a.t)))
            monthly.push(summarize(part, model, lag, {...meta,month:m}));
          recall.push(...coverage(g,model,lag,waves,meta));
        }
        for (const a of g) {
          const q = a[lag], f=assess(a.F,q);
          detail.push({...meta,t:a.t,lag,O:a.O,F:a.F,entry_cents:q.entry,end_cents:q.end,
                       price_side:Math.sign(q.end-q.entry),right:+f.right,early:+f.early,
                       net_bp:f.net,stress_bp:f.stress});
        }
      }
    }
  }
  const tests = pairs(alerts);
  return {
    'bounds.csv':report(alerts),'summary.csv':csv(summary),'monthly.csv':csv(monthly),
    'controls.csv':csv(controls),'coverage.csv':csv(recall),'checks.csv':csv(tests),
    'calls.csv':csv(detail),'decision.json':decision(summary, tests)
  };
}
module.exports = {observations, assess, summarize, coverage, grade};
