'use strict';

const {check, rows, unique} = require('./base.cjs');
const {rebuild, compare, equal, waves} = require('./audit.cjs');
const {draws} = require('./verify.cjs');

function fills(q,d,mode) {
  // Reverse the commission algebra and use the published first-price carry, scaled by entry.
  let start, finish, u, v;
  if (mode==='first') {
    start=q.entry; finish=q.end; u=q.entry_ms; v=q.end_ms;
  } else if (d===1) {
    start=q.start_buy; finish=q.finish_sell; u=q.start_buy_ms; v=q.finish_sell_ms;
  } else {
    start=q.start_sell; finish=q.finish_buy; u=q.start_sell_ms; v=q.finish_buy_ms;
  }
  const at=q.t+q.lag*1000;
  if (!u || !v) {
    check(!start || !finish, 'price with no fill time');
    return {priced:0,hit:0,cost:0,stress:0};
  }
  check(0<start && 0<finish && u>=at && u<=at+9999 && v>=at+1800000 && v<=at+1809999,
        'reference quote too late');
  function amount(rate) {
    const a=start*(10000+d*rate), b=finish*(10000-d*rate);
    return d*(b-a-q.carry_bp*q.entry)/start;
  }
  return {priced:1,hit:+((finish>start && d===1)||(finish<start && d===-1)),cost:amount(7),stress:amount(15)};
}

function verifyRows(g,r) {
  const count=k=>g.reduce((n,v)=>n+k(v),0);
  const correctO=count(a=>a.old.hit), correctF=count(a=>a.current.hit);
  const pricedO=count(a=>a.old.priced), pricedF=count(a=>a.current.priced);
  const mean=(key,k,n)=>n ? count(a=>a[key][k])/n : '';
  compare(r, {n:g.length,changed:count(a=>+(a.O!==a.F)),
    saved:count(a=>a.current.hit*(1-a.old.hit)),broke:count(a=>a.old.hit*(1-a.current.hit)),
    unresolved:count(a=>+(a.O!==a.F && a.current.hit===a.old.hit)),delta:correctF-correctO,
    correctO,correctF,pricedO,pricedF,
    netO:mean('old','cost',pricedO),netF:mean('current','cost',pricedF),
    stressO:mean('old','stress',pricedO),stressF:mean('current','stress',pricedF)});
}

function validateConcentration(g,r,random) {
  const byMonth={}, byBlock={}, groups={};
  for (const a of g) {
    const x=byMonth[a.mm] ||= {n:0,d:0,f:0};
    const b=byBlock[a.block] ||= {n:0,d:0,f:0};
    x.n++; b.n++;
    const dx=a.current.hit-a.old.hit;
    x.d+=dx; b.d+=dx;
    if (a.O!==a.F) {
      x.f++; b.f++;
      const key=a.block+'_'+a.eight;
      groups[key]=(groups[key]||0)+1;
    }
  }
  const totals=g.reduce((s,a)=>s+a.current.hit-a.old.hit,0);
  const m=Object.values(byMonth), b=Object.values(byBlock);
  check(m.length===30 && b.length===5,'calendar counts');
  const remainingMonths=m.map(x=>totals-x.d), remainingBlocks=b.map(x=>totals-x.d);
  const sample=Object.keys(byMonth).sort().map(k=>byMonth[k]);
  const dist=random.map(freq=>{
    let delta=0,n=0;
    for (let i=0;i<30;i++) {
      n+=sample[i].n*freq[i];
      delta+=sample[i].d*freq[i];
    }
    return delta/n;
  }).sort((x,y)=>x-y);
  compare(r,{n:g.length,delta:totals,months_changed:m.filter(x=>x.f).length,
    months_up:m.filter(x=>x.d>0).length,months_down:m.filter(x=>x.d<0).length,
    months_tied:m.filter(x=>x.d===0).length,blocks_changed:b.filter(x=>x.f).length,
    tile_count:Object.keys(groups).length,largest_tile:Math.max(...Object.values(groups)),
    drop_month_min:Math.min(...remainingMonths),drop_month_max:Math.max(...remainingMonths),
    drop_block_min:Math.min(...remainingBlocks),drop_block_max:Math.max(...remainingBlocks),
    low:(dist[124]+159*dist[125])/160,high:(159*dist[19874]+dist[19875])/160});
}

function verifyReceipt(input, locked, files, main) {
  const calls=rebuild(input,locked);
  const byKey=unique(rows(input(4)).concat(rows(input(5))), q=>q.t+':'+q.lag);
  const items=rows(files['latency.csv']);
  const blocks=rows(files['blocks.csv']), cells=rows(files['changes.csv']);
  const concentration=rows(files['concentration.csv']);
  const core=rows(main['summary.csv']);
  const weight=draws();
  let samples=0, missing=0;
  for (const r of items) {
    const match = a => a.panel===r.panel && a.window===r.window;
    const select = (a,source) => source==='all' || a.O===(source==='long' ? 1 : -1);
    const g=calls.filter(a=>match(a) && select(a,r.from)).map(a=>{
      const q=byKey.get(a.t+':'+r.lag);
      return {...a,old:fills(q,a.O,r.how),current:fills(q,a.F,r.how)};
    });
    verifyRows(g,r);
    if (r.from!=='all') continue;
    samples+=g.length;
    missing+=g.filter(a=>!a.current.priced).length;
    if (r.how==='first' && [180,360].includes(r.lag)) {
      const primary=core.find(a=>match(a) && a.model==='F' && a.group==='all' && a.lag===r.lag);
      compare(primary,{right:r.correctF,initial:r.correctO,net_bp:r.netF,stress_bp:r.stressF});
      const keep = a=>match(a) && r.lag===a.lag;
      for (const line of blocks.filter(keep)) verifyRows(g.filter(a=>a.block===line.block && select(a,line.from)),line);
      let swapped=0;
      for (const line of cells.filter(keep)) {
        const matched=g.filter(a=>a.block===line.block && a.eight===line.pattern && select(a,line.from));
        check(matched.every(a=>a.O!==a.F),'unmodified tile');
        swapped+=matched.length;
        verifyRows(matched,line);
      }
      equal(swapped,r.changed,'all changed votes represented');
      if (r.window==='primary') validateConcentration(g,concentration.find(keepPrimary),weight);
      function keepPrimary(c) {return c.panel===r.panel && c.lag===r.lag;}
    }
  }
  waves(calls,input,files['waves.csv']);
  check(samples===13760 && blocks.length===72 && items.length===96 && concentration.length===4,
        'delivery dimensions');
  return JSON.stringify({samples,unpriced_F:missing,rows:items.length,blocks:blocks.length,
    cells:cells.length,concentration:concentration.length,waves:192},null,2)+'\n';
}
module.exports={verifyReceipt};
