'use strict';

// Deliberately independent of the production of the votes and grade files.
// Rebuild the histories by searching the prior price tape for each individual call.
const {rows, check, unique} = require('./base.cjs');

function equal(x, y, field) {
  if (x === y) return;
  check(Number.isFinite(x) && Number.isFinite(y) && Math.abs(x-y) < 1e-8,
        field+' mismatch: '+x+' vs '+y);
}
function compare(obj, expected) {
  for (const [k,v] of Object.entries(expected)) equal(obj[k],v,k);
}
const count = (arr, fn) => arr.filter(fn).length;
const sum = arr => arr.reduce((s,x)=>s+x,0);
const same = (u,v,keys) => keys.every(k=>u[k]===v[k]);

function rebuild(input, cached) {
  const old = unique(rows(input(1)), x=>x.t);
  const previous = rows(input(2), ['model','t','O','entry','end','lag','first_side','funding_bp',
    'net_bp','gross_bp','stress_bp','pre_sec','hit_sec','priced','full','funded','panel','window']);
  const prices = unique(previous.filter(q=>q.model==='O'), q=>q.t+q.lag*1000);
  check(prices.size===3440, 'price ledger');
  const calls = rows(input(0)).sort((a,b)=>a.t-b.t);
  const trace = unique(rows(cached['train.csv']), x=>x.panel+x.block);
  const list = unique(rows(cached['votes.csv']), x=>x.t);
  const counts = {};
  for (const a of calls) {
    const b=old.get(a.t);
    check(same(a,b,['panel','block','window','O']), 'earlier roster');
    Object.assign(a,{E:b.E,J:b.J});
    const truth = [];
    for (const lag of [180,360]) {
      const p=prices.get(a.t+lag*1000);
      check(p && p.panel===a.panel && p.window===a.window && p.t===a.t && p.lag===lag &&
            p.full===1 && p.priced && p.O===a.O && p.entry>0 && p.end>0, 'priced ledger');
      equal(p.O*(p.end/p.entry-1)*1e4,p.gross_bp,'gross');
      equal(p.gross_bp-p.funding_bp-7*(1+p.end/p.entry),p.net_bp,'reference cost');
      equal(p.gross_bp-p.funding_bp-15*(1+p.end/p.entry),p.stress_bp,'reference stress');
      truth.push(Math.sign(p.end-p.entry));
      a[lag]=p;
    }
    a.y=truth;
    a.half=new Date(a.block).toISOString().substring(0,7);
    a.mm=new Date(a.t).toISOString().substring(0,7);
    a.eight=[a.O,a.C,a.M,a.X,a.L,a.Z,a.E,a.J].map(v=>v===1?'U':'D').join('');
    a.three=[a.O,a.E,a.J].map(v=>v===1?'U':'D').join('');
    a.V = a.eight.split('U').length-1;
    a.V = a.V===4 ? a.O : a.V>4 ? 1 : -1;
  }
  for (const a of calls) {
    const past = calls.filter(b=>b.panel===a.panel && b.block<a.block);
    // The history ends 1440 + 37 minutes before the boundary.
    const permitted = a.block - (1440+37)*60000;
    const history = past.filter(b=>b.t<=permitted);
    check(history.length === count(calls,b=>b.panel===a.panel && b.t<=permitted), 'history window');
    for (const [type,digit,target] of [['eight',8,'F'],['three',3,'S']]) {
      const cohort = history.filter(b=>b[type]===a[type]);
      const votesFor = sum(cohort.map(b=>count(b.y,y=>y===b.O)));
      const votesAgainst = sum(cohort.map(b=>count(b.y,y=>y===-b.O)));
      const net = (votesFor-votesAgainst)/2;
      a['train'+digit] = cohort.length;
      a['net'+digit] = net;
      a[target] = votesAgainst-votesFor>4 ? -a.O : a.O;
    }
    const prior = list.get(a.t);
    check(prior && same(prior,a,Object.keys(prior)), 'locked prediction '+a.t);
    const id = a.panel+a.block;
    if (!counts[id]) {
      const latest = history.at(-1)?.t||0;
      compare(trace.get(id), {training:history.length,earliest:history[0]?.t||0,latest,
        last_mature:latest ? latest+37*60000 : 0,allowed_through:a.block-86400000,
        patterns3:new Set(history.map(b=>b.three)).size,patterns8:new Set(history.map(b=>b.eight)).size});
    }
    counts[id]=(counts[id]||0)+1;
  }
  for (const [k,n] of Object.entries(counts)) equal(trace.get(k).test,n,'block size');
  check(trace.size===12 && list.size===1720 && calls.length===1720, 'lock sizes');
  return calls;
}

// Use a single integer as a set of all possible pairs of hit counts. Shift
// by x*(n+1)+y to add x fast hits and y slow hits. No frontier pruning.
function integerOpt(cells) {
  const n=sum(cells.map(c=>c[0]));
  const width=BigInt(n+1), bits=(1n<<width)-1n;
  let feasible=1n;
  for (const [size,fast,slow] of cells) {
    const up=BigInt(fast)*width + BigInt(slow);
    const down=BigInt(size-fast)*width + BigInt(size-slow);
    feasible = (feasible<<up) | (feasible<<down);
  }
  let m3=0,m6=0,joint=0;
  for (let i=0;i<=n;i++,feasible>>=width) {
    const row=feasible & bits;
    if (!row) continue;
    const max=row.toString(2).length-1;
    m3=i;
    m6=Math.max(m6,max);
    joint=Math.max(joint,Math.min(i,max));
  }
  check(feasible===0n,'out of range');
  return {n,m3,m6,joint};
}

function limits(all, file) {
  const combined=rows(file);
  for (const r of combined) {
    const bins={};
    for (const a of all) {
      if (a.panel!==r.panel || a.window!=='primary') continue;
      const id=(r.policy==='fixed'?'':a.half)+a[r.symbols];
      const x=bins[id] ||= [0,0,0];
      check(!a.y.includes(0),'binary prices');
      x[0]++;
      x[1]+=+(a.y[0]===1);
      x[2]+=+(a.y[1]===1);
    }
    const cells=Object.values(bins);
    const opt=integerOpt(cells);
    const need=Math.floor((7*opt.n+9)/10);
    compare(r, {...opt, groups:cells.length, singleton:count(cells,c=>c[0]===1),
                need, shortfall:Math.max(need-opt.joint,0), max_rate:opt.joint/opt.n,
                relaxed_keep600:Math.min(1,opt.joint/600)});
  }
  check(combined.length===8,'scope of bounds');
}

function rescore(a, k, lag) {
  const d=a[k], p=a[lag];
  const correct = d*(p.end-p.entry)>0;
  const first = d===p.first_side && p.hit_sec!==-1;
  const early = correct && first && p.hit_sec>=300 && p.hit_sec<=1799 && p.pre_sec===-1;
  const gross = p.O*d*p.gross_bp;
  const funding = p.O*d*p.funding_bp;
  const net = gross-funding-7*((p.end+p.entry)/p.entry);
  const stress = gross-funding-15*((p.end+p.entry)/p.entry);
  return {correct,first,early,gross,funding,net,stress};
}

function part(a,r) {
  if (a.panel!==r.panel || a.window!==r.window) return false;
  if (r.month) return a.mm===r.month;
  switch(r.group) {
    case 'all': return true;
    case 'long': return a[r.model]===1;
    case 'short': return a[r.model]===-1;
    case 'from_long': return a.O===1;
    case 'from_short': return a.O===-1;
    case 'warm': return a.half!=='2023-12';
    case 'seen': return a.train8>0;
    case 'unseen': return a.train8===0;
    default: throw Error('unexpected group');
  }
}

function recount(data, files) {
  const byTime=unique(data,a=>a.t);
  const entries=rows(files['calls.csv']);
  const book=unique(entries,r=>r.t+'/'+r.lag);
  for (const r of book.values()) {
    const a=byTime.get(r.t), p=a[r.lag], v=rescore(a,'F',r.lag);
    compare(r,{panel:a.panel,window:a.window,O:a.O,F:a.F,entry_cents:p.entry,end_cents:p.end,
               price_side:Math.sign(p.end-p.entry),right:+v.correct,early:+v.early,net_bp:v.net,stress_bp:v.stress});
  }
  const summary=rows(files['summary.csv']), monthly=rows(files['monthly.csv']);
  for (const r of [...summary,...monthly]) {
    const list=data.filter(a=>part(a,r)), n=list.length;
    const old=list.map(a=>rescore(a,'O',r.lag));
    const newer=list.map(a=>rescore(a,r.model,r.lag));
    const both=list.map(a=>rescore(a,r.model,r.lag===180?360:180));
    const right=count(newer,x=>x.correct);
    const initial=count(old,x=>x.correct);
    const mean=k=>n?sum(newer.map(q=>q[k]))/n:'';
    compare(r,{n,initial,right,rate:n?right/n:'',longs:count(list,a=>a[r.model]>0),
      flips:count(list,a=>a.O!==a[r.model]),
      saved:count(newer,(x,i)=>x.correct&&!old[i].correct),broke:count(newer,(x,i)=>!x.correct&&old[i].correct),
      delta:right-initial,first:count(newer,x=>x.first),early:count(newer,x=>x.early),
      both:count(newer,(x,i)=>x.correct&&both[i].correct),both_early:count(newer,(x,i)=>x.early&&both[i].early),
      funded:sum(list.map(a=>a[r.lag].funded)),positive:count(newer,x=>x.net>0),
      gross_bp:mean('gross'),funding_bp:mean('funding'),net_bp:mean('net'),stress_bp:mean('stress')});
  }
  const controls=rows(files['controls.csv']);
  for (const r of controls) {
    const list=data.filter(a=>a.panel===r.panel && a.window===r.window);
    compare(r,{n:list.length,abstain:count(list,a=>a[r.model]===0),
               right:count(list,a=>a[r.model]*a.y[r.lag===180?0:1]>0)});
  }
  check(book.size===3440 && monthly.length===576 && summary.length===256 && controls.length===48,
        'complete grade');
}

function waves(data, input, file) {
  const market=rows(input(3));
  const rec=rows(file);
  for (const r of rec) {
    const eligible=market.filter(w=>w.window===r.window);
    const byTime=eligible.map(w=>w.touch+r.edge*1000);
    const hit=new Int8Array(eligible.length);
    for (const a of data) {
      if (a.panel!==r.panel || a.window!==r.window) continue;
      const receipt=a.t+r.lag*1000;
      let lo=0, hi=byTime.length;
      while (lo<hi) {
        const m=(lo+hi)>>>1;
        if (byTime[m]-receipt>=300000) hi=m;
        else lo=m+1;
      }
      if (lo<byTime.length && byTime[lo]-receipt<=1800000) {
        check(!hit[lo], 'two alerts assigned to one wave');
        hit[lo]=a[r.model];
      }
    }
    const bag=[0,0,0];
    for (let i=0;i<hit.length;i++) {
      const d=eligible[i].side;
      if (r.side==='all' || d===(r.side==='long'?1:-1)) bag[1+hit[i]*d]++;
    }
    compare(r,{waves:sum(bag),hit:bag[2],wrong:bag[0],missing:bag[1]});
  }
  check(rec.length===192, 'wave tables');
}

module.exports={rebuild,limits,integerOpt,recount,waves,compare,equal};
