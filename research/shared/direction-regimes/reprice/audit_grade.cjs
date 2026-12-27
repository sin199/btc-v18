'use strict';

const {insist,match,parse,index,count}=require('./audit_model.cjs');
const sum=(list,f)=>list.reduce((s,x)=>s+f(x),0);
const mean=(list,f)=>list.length?sum(list,f)/list.length:'';

function trade(a,model,lag,how='first') {
  const d=a[model], p=a[lag];
  const l=how==='first'?'entry':('start_'+(d>0?'buy':'sell'));
  const r=how==='first'?'end':('finish_'+(d>0?'sell':'buy'));
  for (const [field,shift] of [[l,0],[r,1800000]]) {
    const base=a.t+lag*1000+shift,stamp=p[field+'_ms'];
    insist(p[field]>0 ? stamp>=base && stamp<base+10000 : !stamp,'timestamp or price');
  }
  const x=p[l],y=p[r],ok=x>0 && y>0 && Number.isFinite(p.funding_usdt);
  const scale=d*10000;
  const gross_bp=ok?scale*(y/x-1):0;
  const funding_bp=ok?scale*100*p.funding_usdt/x:0;
  const cost=k=>ok?(scale*(y-x)-k*(x+y)-100*scale*p.funding_usdt)/x:0;
  const right=+(ok && (d===1?y>x:x>y));
  const first=+(p.full && p.hit_sec>=0 && p.side===d);
  const early=+(right && first && p.pre_sec===-1 && p.hit_sec>=300 && p.hit_sec<=1799);
  return {right,first,early,ok,funding_bp,gross_bp,net_bp:cost(7),stress_bp:cost(15)};
}

function groupOK(a,row) {
  const key=row.group;
  const d=a[row.model];
  if(row.window!==a.window) return false;
  if(row.month) return row.month===a.mm;
  if(row.block) return row.block===a.block;
  const f={all:true,long:d===1,short:d===-1,from_long:a.O===1,from_short:a.O===-1,
    warm:a.mm>='2024-06',changed:d!==a.O,clean:!!a.complete,jump:!a.complete,
    pressure_fails:a.O!==a.R};
  insist(key in f,'group key');
  return f[key];
}

function verifyScores(data,files) {
  const ledger=parse(files['ledger.csv']);
  const book=index(data);
  insist(ledger.length===1474,'exposure count');
  index(ledger,a=>[a.t,a.lag]);
  for(const r of ledger) {
    const a=book[r.t],q=a[r.lag],p=trade(a,'B',r.lag);
    insist([180,360].includes(r.lag) && p.ok,'main clock');
    match(r,{B:a.B,O:a.O,window:a.window,entry:q.entry,end:q.end,pre_sec:q.pre_sec,
      hit_sec:q.hit_sec,first:q.side,correct:p.right,early:p.early,funding_bp:p.funding_bp,
      net_bp:p.net_bp,stress_bp:p.stress_bp});
  }
  const sets={summary:320,block:96,calendar:144};
  for(const [file,expected] of Object.entries(sets)) {
    const scores=parse(files[file+'.csv']);
    index(scores,z=>[z.window,z.model,z.lag,z.month||z.group||z.block]);
    insist(scores.length===expected,'report size');
    for(const r of scores) {
      const m=r.model,l=r.lag,other=l===180?360:180;
      const g=data.filter(a=>groupOK(a,r)), n=g.length;
      const hits=g.map(a=>trade(a,m,l));
      const changed=g.filter(a=>a[m]!==a.O);
      const right=count(hits,x=>x.right);
      const initial=count(g,a=>trade(a,'O',l).right);
      const saved=count(changed,a=>trade(a,m,l).right);
      const broke=count(changed,a=>trade(a,'O',l).right);
      const z={n,initial,right,rate:n?right/n:'',longs:count(g,a=>a[m]===1),
        flips:changed.length,saved,broke,delta:right-initial,
        first:count(hits,x=>x.first),early:count(hits,x=>x.early),
        both:count(g,a=>trade(a,m,l).right && trade(a,m,other).right),
        both_early:count(g,a=>trade(a,m,l).early && trade(a,m,other).early),
        funded:sum(g,a=>a[l].events),positive:count(hits,x=>x.net_bp>0)};
      for(const k of ['gross_bp','funding_bp','net_bp','stress_bp']) z[k]=mean(hits,x=>x[k]);
      match(r,z);
    }
  }
  const simple=parse(files['controls.csv']);
  insist(simple.length===36,'controls');
  index(simple,a=>[a.window,a.lag,a.model]);
  for (const r of simple) {
    const t=data.filter(a=>a.window===r.window);
    const sign=a=>Math.sign(a[r.lag].end-a[r.lag].entry);
    match(r,{n:t.length,flat:count(t,a=>!a[r.model]),
      right:count(t,a=>sign(a)!==0 && a[r.model]===sign(a))});
  }
  return {...sets,ledger:ledger.length,controls:simple.length};
}
function verifyDelivery(data,files) {
  const rec=parse(files['receipt.csv']),paused=parse(files['wait.csv']);
  insist(rec.length===40 && paused.length===4,'delivery');
  index(rec,a=>[a.window,a.lag,a.method,a.how]);
  index(paused,a=>[a.window,a.from]);
  let priceChecks=0,unavailable=0;
  for (const r of rec) {
    const g=data.filter(a=>a.window===r.window),l=r.lag;
    insist(r.method==='O' || (r.method==='B' && ![120,300].includes(l)),'impossible delivery');
    const scored=g.map(a=>trade(a,r.method,l,r.how));
    const paid=scored.filter(x=>x.ok);
    const right=count(paid,x=>x.right);
    const ref=count(g,a=>trade(a,'O',l,r.how).right);
    const first=r.how==='first';
    match(r,{n:g.length,priced:paid.length,right,delta:right-ref,
      net_bp:mean(paid,x=>x.net_bp),stress_bp:mean(paid,x=>x.stress_bp),
      pre:first?count(g,a=>a[l].pre_sec!==-1):'',early:first?count(paid,x=>x.early):''});
    priceChecks+=g.length;
    unavailable+=g.length-paid.length;
  }
  for(const r of paused) {
    const g=data.filter(a=>a.window===r.window), i=r.from,j=r.to;
    insist((i===120 || i===300) && i+60===j,'late comparison');
    const pre=a=>trade(a,'O',i).right;
    const post=a=>trade(a,'O',j).right;
    const old=count(g,pre), still=count(g,post), now=count(g,a=>trade(a,'B',j).right);
    const gained=count(g,a=>!pre(a)&&post(a));
    const lost=count(g,a=>pre(a)&&!post(a));
    const valid=g.filter(a=>trade(a,'O',i).ok && trade(a,'O',j).ok);
    match(r,{n:g.length,old,still,now,won:gained,lost,wait:gained-lost,
      correction:now-still,total:now-old,prior:count(g,a=>a[i].pre_sec>=0),
      between:count(g,a=>a[i].pre_sec===-1 && a[j].pre_sec!==-1),
      latest:count(g,a=>a[j].pre_sec>=0),priced:valid.length,
      originalHit:count(g,a=>a[i].full && a.O===a[i].side && a[i].hit_sec>=0 && a[i].hit_sec<60),
      mean_move_during_wait_bp:mean(valid,a=>a.O*10000*(a[j].entry/a[i].entry-1))});
  }
  return {scenarios:rec.length,priceChecks,unavailable,waiting:paused.length};
}

// Work from each alert towards the wave clock, with a separate binary search.
function verifyWaves(data,files,input) {
  const all=parse(input(3)),table=parse(files['recall.csv']);
  index(table,r=>[r.window,r.model,r.lag,r.edge,r.side]);
  insist(table.length===120,'wave reports');
  for(const r of table) {
    const waves=all.filter(x=>x.window===r.window &&
      (r.side==='all' || (x.side===1?'long':'short')===r.side)).sort((a,b)=>a.touch-b.touch);
    const candidates=data.filter(a=>a.window===r.window);
    let hit=0,wrong=0;
    const used=new Set();
    for(const a of candidates) {
      const start=a.t+(r.lag+300-r.edge)*1000;
      let lo=0,hi=waves.length;
      while(lo<hi) {
        const mid=(lo+hi)>>1;
        if(waves[mid].touch<start) lo=mid+1;
        else hi=mid;
      }
      for(let k=lo;k<waves.length && waves[k].touch<=start+1500000;k++) {
        insist(!used.has(k),'double wave attribution');
        used.add(k);
        if(waves[k].side===a[r.model]) hit++;
        else wrong++;
      }
    }
    match(r,{waves:waves.length,hit,wrong,missing:waves.length-used.size});
  }
  return table.length;
}
module.exports={verifyScores,verifyDelivery,verifyWaves};
