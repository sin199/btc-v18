'use strict';

// Separate parser, market labels from the older ledger, and an augmented QR fit.
// This file does not import the forecasting or grading implementation.
function insist(condition,message) { if(!condition) throw Error(message); }

function parse(s) {
  const lines=s.trimEnd().split(/\r?\n/);
  const keys=lines.shift().split(',');
  insist(!s.includes('"') && keys.length===new Set(keys).size,'CSV format');
  const data=[];
  for (const line of lines) {
    const row={}, values=line.split(',');
    insist(values.length===keys.length,'CSV width');
    let j=0;
    for (const str of values) {
      const v=str==='True'?true:str==='False'?false:(str.length && isFinite(str))?+str:str;
      row[keys[j++]]=v;
    }
    data.push(row);
  }
  return data;
}
function index(xs,k=x=>x.t) {
  const dict=Object.create(null);
  for(const a of xs) {
    const id=k(a);
    insist(dict[id]===undefined,'duplicate key '+id);
    dict[id]=a;
  }
  return dict;
}
function match(obj,target) {
  insist(obj,'missing row');
  for (const [k,expected] of Object.entries(target)) {
    const y=obj[k];
    if (expected===y) continue;
    insist(Number.isFinite(y) && Number.isFinite(expected) && Math.abs(expected-y)<1e-8,
      'difference at '+k+' '+expected+' vs '+y);
  }
}
const count=(g,p)=>g.filter(p).length;
const month=t=>new Date(t).toISOString().slice(0,7);
const bins=Array.from({length:6},(_,i)=>Date.UTC(2023,11+6*i,1));
const times=[120,150,180,300,330,360];
const id=a=>a.t+'_'+a.lag;
function design(x,m) {
  const f=m==='D'?x.df:x.f;
  const a=m==='D'?x.da:m==='N'?x.prior:x.a;
  const k=f>0 && a<0?-f*a:0;
  return [1,x.g,m==='D'?x.dv:x.v,f,a,k].slice(0,m==='A'?4:m==='Q'?5:6);
}

function qr(past,model) {
  const n=design(past[0],model).length;
  const R=Array.from({length:n},(_,i)=>{
    const a=Array(n+1).fill(0);
    a[i]=Math.sqrt(20);
    if(!i) a[n]=a[i]/10;
    return a;
  });
  for (const x of past) {
    const u=design(x,model).concat([x.label]);
    for(let j=0;j<n;j++) {
      const a=R[j],denom=Math.hypot(a[j],u[j]);
      const c=a[j]/denom, s=u[j]/denom;
      for(let l=j;l<=n;l++) {
        const a0=a[l], u0=u[l];
        a[l]=a0*c+u0*s;
        u[l]=u0*c-a0*s;
      }
    }
  }
  const b=[];
  for (let j=n-1;j>=0;j--) {
    let y=R[j][n];
    for(let i=n-1;i>j;i--) y-=R[j][i]*b[i];
    b[j]=y/R[j][j];
  }
  return b;
}

function rebuild(read,locked) {
  const h=parse(read(0)).filter(a=>a.panel==='H').sort((a,b)=>a.t-b.t);
  const raw=index(parse(read(7))),agg=index(parse(read(6))),minutes=index(parse(read(9)));
  const prices=index(parse(read(5)),id);
  const tape=index(parse(read(8)).filter(q=>q.lag===120));
  const earlier=index(parse(read(2)).filter(z=>z.panel==='H' && z.model==='O'),id);
  const features=index(parse(locked['features.csv']));
  const votes=index(parse(locked['votes.csv']));
  const fits=parse(locked['fits.csv']);
  const out=[];
  let prior=0;
  for (const z of h) {
    const {t,window,O}=z;
    const x=raw[t], y=agg[t], u=tape[t], bar=minutes[t];
    const block=bins.filter(b=>t>=b).at(-1);
    insist(t%1800000===0 && t<Date.UTC(2026,11,1) && (!out.length || t-out.at(-1).t>=3600000) &&
      (block===bins[5]?'recent':'primary')===window && z.block===block,'calendar and cooldown');
    insist(x.G===y.G && x.G===z.orig && y.ready && y.screen && y.direction===O && O===Math.sign(x.G),
      'original H screen');
    insist(x.last60===y.close60 && x.last30===y.close90 && x.last60>0 && x.last30>0 &&
      x.buy30+x.sell30>0 && y.buy30+y.sell30>0,'two-source feature coverage');
    if (bar) match(bar,{G:x.G,u_close:x.last60,u_buy:100000*x.buy60,u_sell:100000*x.sell60});
    else insist(new Date(t).toISOString().startsWith('2024-11-30'),'other missing bar');
    const q=prices[t+'_120'];
    const deadlines=[q.start_buy_ms,q.start_sell_ms,u.entry_ms];
    insist(Math.min(...deadlines)>=t+120000 && Math.max(...deadlines)<t+130000 &&
      Math.min(q.start_buy,q.start_sell,u.entry)>0,'two observable sides');
    const low=Math.min(q.start_buy,q.start_sell), high=Math.max(q.start_buy,q.start_sell);
    const distance=Math.max(0,low-x.last30)+Math.min(0,high-x.last30);
    const clip=u=>Math.sign(u)*Math.min(Math.abs(u),1);
    const a=clip(2000*distance*O/x.last30);
    const f=O*(x.buy30-x.sell30)/(x.sell30+x.buy30);
    const complete=+(x.usable===1 && q.start_buy_jump===0 && q.start_sell_jump===0);
    const v=clip(O*(x.last30/x.last60-1)*2000);
    const w={t,window,block,O,g:Math.min(1,Math.abs(x.G)*2e-8),v,f,a,prior,
      dv:clip(O*(y.close90/y.close60-1)*2000),df:O*(y.buy30-y.sell30)/(y.sell30+y.buy30),
      da:clip(O*(u.entry/y.close90-1)*2000),ok:1,alt:1,complete,wait:Math.max(...deadlines.slice(0,2))-t-120000,
      R:f>0 && O*distance<0?-O:O,follow:Math.sign(distance),fade:-Math.sign(distance)};
    for(const k of ['long','short','move15','reverse15','move1','reverse1']) w[k]=z[k];
    match(features[t],w);
    w.mm=month(t);
    w.no_bar=+!bar;
    w.diff_buy=+(x.buy30!==y.buy30);
    w.diff_sell=+(x.sell30!==y.sell30);
    w.diff_first=+(u.entry!==q.entry);
    w.diff_time=+(u.entry_ms!==q.entry_ms);
    for (const lag of times) w[lag]=prices[t+'_'+lag];
    w.label=0;
    for (const lag of [180,360]) {
      const ref=earlier[t+'_'+lag],p=w[lag];
      match(ref,{t,window,block,O,priced:true,full:1,entry:p.entry,end:p.end,
        lag,first_side:p.side,hit_sec:p.hit_sec,pre_sec:p.pre_sec,funding_bp:O*p.carry_bp});
      insist(ref.entry>0 && ref.end>0 && p.end_ms<t+37*60000,'old labels mature');
      w.label+=O*Math.sign(ref.end-ref.entry)*.5;
    }
    prior=a;
    out.push(w);
  }
  let numFits=0,maxError=0;
  for(const b of bins) for (const d of [-1,1]) {
    const past=out.filter(a=>a.O===d && a.t<=b-(1440+37)*60000);
    const test=out.filter(a=>a.block===b && a.O===d);
    const last=past.length?past.at(-1).t:0;
    for (const model of ['D','N','B','Q','A']) {
      const found=fits.filter(r=>r.block===b && r.from===d && r.model===model);
      insist(found.length===1,'fit ID');
      const weights=past.length>=30?qr(past,model):[];
      const spec={n:past.length,last,matured:last?last+2220000:0,until:b-86400000,test:test.length};
      for(let i=0;i<6;i++) spec['b'+i]=weights[i]??'';
      match(found[0],spec);
      numFits+=+(weights.length>0);
      for (const w of test) {
        const vote=votes[w.t];
        const pred=weights.length?design(w,model).reduce((s,x,j)=>s+x*weights[j],0):'';
        w[model]=pred!=='' && pred<0?-d:d;
        match(vote,{block:b,window:w.window,O:d,R:w.R,[model]:w[model],[model+'_score']:pred});
        if(pred!=='') maxError=Math.max(maxError,Math.abs(vote[model+'_score']-pred));
      }
    }
    for(const w of test) {
      w.strict=w.complete?w.B:d;
      match(votes[w.t],{strict:w.strict});
    }
  }
  insist([features,votes].every(x=>Object.keys(x).length===737) && out.length===737 && fits.length===60,
    'complete forecasts');
  const sources=['primary','recent'].map(window=>{
    const sub=out.filter(a=>a.window===window);
    const q={window,n:sub.length};
    for(const k of ['no_bar','diff_buy','diff_sell','diff_first','diff_time','complete']) q[k]=count(sub,x=>x[k]);
    return {...q,max_wait_ms:Math.max(...sub.map(x=>x.wait)),changed:count(sub,x=>x.B!==x.O),
      different_Q:count(sub,x=>x.Q!==x.B),different_D:count(sub,x=>x.D!==x.B),
      changed_on_jump:count(sub,x=>x.B!==x.O && !x.complete)};
  });
  return {out,report:{sources,fitted:numFits,cold:60-numFits,prior_price_pairs:Object.keys(earlier).length,
    independent_qr_predictions:out.length*5,max_score_error_below_1e_8:maxError<1e-8}};
}
module.exports={rebuild,qr,insist,parse,index,match,count,month};
