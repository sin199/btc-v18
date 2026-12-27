'use strict';

const {check, rows, csv, unique, key, total, pattern, simple, lags, panels, edges,
       horizon, gap} = require('./base.cjs');

function inputs(raw) {
  const v = rows(raw(0));
  const other = unique(rows(raw(1)), x => x.t);
  check(v.length === 1720 && new Set(v.map(r => r.t)).size === v.length, 'roster');
  const seen = new Map();
  const result = [];
  for (const a of v.sort((a,b) => a.t-b.t)) {
    const {t, block, window, panel, O} = a;
    const b = other.get(t);
    check(b && b.O === O && b.panel === panel && b.window === window && b.block === block, 'old vote');
    check(panels.includes(panel) && t - (seen.get(panel) || 0) >= 3600000, 'cooldown');
    seen.set(panel, t);
    const i = edges.indexOf(block);
    check(i >= 0 && t >= block && t + horizon <= edges.at(-1) && t < edges[i+1], 'time block');
    check(window === (i < 5 ? 'primary' : 'recent'), 'window');
    const record = {t, block, window, panel};
    for (const k of 'OCMXLZEJ') {
      const d = (k === 'E' || k === 'J') ? b[k] : a[k];
      check(Math.abs(d) === 1, 'non-binary');
      record[k] = d;
    }
    for (const k of simple) {
      check(a[k] === b[k] && [-1,0,1].includes(a[k]), 'simple control');
      record[k] = a[k];
    }
    result.push(record);
  }
  return result;
}

function knownMoves(raw) {
  const map = new Map();
  for (const [panel, k] of [['H',5], ['P',4]]) {
    const q = rows(raw(k), ['t','lag','entry','end','valid','end_ms']);
    for (const z of q) {
      if (!lags.includes(z.lag)) continue;
      const id = key(z.t, z.lag);
      check(!map.has(id), 'duplicate reference price');
      if (z.valid) check(z.end_ms < z.t + horizon, 'unmatured training label');
      const d = z.valid ? Math.sign(z.end-z.entry) : 0;
      map.set(id, {panel, d});
    }
  }
  // Only completed training times are queried from the frozen archive.
  return a => {
    let sum = 0;
    for (const lag of lags) {
      const m = map.get(key(a.t, lag));
      check(m && m.panel === a.panel, 'missing row');
      sum += a.O * m.d;
    }
    return sum / 2;
  };
}

function build(list, move) {
  const calls = [], blocks = [];
  for (const panel of panels) {
    const clock = list.filter(a => a.panel === panel);
    for (const block of edges.slice(0,-1)) {
      const train = clock.filter(a => a.t + horizon <= block-gap);
      const test = clock.filter(a => a.block === block);
      const paired = new Map();
      const short = new Map();
      for (const a of train) {
        const label = move(a);
        for (const [dict,names] of [[paired,'OCMXLZEJ'],[short,'OEJ']]) {
          const sign = pattern(a,names);
          const current = dict.get(sign) || {n:0, value:0};
          current.n++;
          current.value += label;
          dict.set(sign, current);
        }
      }
      blocks.push({panel, block, training:train.length,
                   earliest:train[0]?.t || 0, latest:train.at(-1)?.t || 0,
                   last_mature:train.length ? train.at(-1).t+horizon : 0,
                   allowed_through:block-gap, test:test.length, patterns8:paired.size, patterns3:short.size});
      for (const a of test) {
        const eight = pattern(a,'OCMXLZEJ');
        const three = pattern(a,'OEJ');
        const u = paired.get(eight) || {n:0, value:0};
        const v = short.get(three) || {n:0, value:0};
        const F = u.value + 2 < 0 ? -a.O : a.O;
        const S = v.value + 2 < 0 ? -a.O : a.O;
        const V = Math.sign(total([...eight], ch => ch === 'U' ? 1 : -1)) || a.O;
        const {panel,window,block,t,O} = a;
        calls.push({panel,window,block,t,O,eight,three,train8:u.n,net8:u.value,
                    train3:v.n,net3:v.value,F,S,V,...Object.fromEntries(simple.map(k=>[k,a[k]]))});
      }
    }
  }
  check(calls.length === list.length, 'dropped timing');
  return {'votes.csv':csv(calls.sort((x,y) => x.t-y.t)), 'train.csv':csv(blocks)};
}

function lock(raw) {
  return build(inputs(raw), knownMoves(raw));
}
module.exports = {inputs, knownMoves, build, lock};
