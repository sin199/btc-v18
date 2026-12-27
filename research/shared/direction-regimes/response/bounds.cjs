'use strict';

// Every instance of one vote pattern must receive the same direction.
// state[i] is the best 360-second score for exactly i hits at 180 seconds.
const {check, group, total, csv} = require('./base.cjs');

function limit(cells) {
  let state = [0], n = 0, m3 = 0, m6 = 0;
  for (const [size, u3, u6] of cells) {
    check(size > 0 && Math.min(u3,u6) >= 0 && Math.max(u3,u6) <= size, 'binary cell');
    m3 += Math.max(u3, size-u3);
    m6 += Math.max(u6, size-u6);
    const next = Array(n+size+1).fill(-1);
    for (let i=0; i<=n; ++i) {
      if (state[i] < 0) continue;
      next[i+u3] = Math.max(next[i+u3], state[i]+u6);
      next[i+size-u3] = Math.max(next[i+size-u3], state[i]+size-u6);
    }
    n += size;
    state = next;
  }
  const joint = Math.max(...state.map((x,i) => Math.min(x,i)));
  check(Math.max(...state) === m6 && state[m3] >= 0 && joint <= Math.min(m3,m6), 'upper bounds');
  return {n, m3, m6, joint};
}

function report(part) {
  const table = [];
  for (const panel of ['H','P']) {
    const list = part.filter(a => a.panel === panel && a.window === 'primary');
    check(list.length === (panel === 'H' ? 603 : 787), 'main sample');
    for (const symbols of ['three','eight']) {
      for (const policy of ['fixed','by_half_year']) {
        const map = group(list, a => (policy === 'fixed' ? '' : a.block) + a[symbols]);
        const cells = [];
        for (const g of map.values()) {
          check(g.every(a => Math.abs(a.s3) === 1 && Math.abs(a.s6) === 1), 'strict signed truth');
          cells.push([g.length, total(g,a=>a.s3>0), total(g,a=>a.s6>0)]);
        }
        const exact = limit(cells);
        const need = Math.ceil(7*exact.n/10);
        table.push({panel,symbols,policy,groups:map.size,
                    singleton:cells.filter(x=>x[0]===1).length,
                    ...exact,need,shortfall:Math.max(0,need-exact.joint),
                    max_rate:exact.joint/exact.n,relaxed_keep600:Math.min(1,exact.joint/600)});
      }
    }
  }
  return csv(table);
}
module.exports = {limit,report};
