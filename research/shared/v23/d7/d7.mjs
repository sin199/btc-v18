// D7 predicts two starting clocks separately. Scores are not probabilities.
export const weightsSha256='6a297c60b0828d01bc41b8fbdbe682ed28940f39ed4ff1b9a5ac0f9851927185';
const step=300000, warmup=96, windows=[1,3,6,12,36], horizons=[30,45,60];
const names=windows.flatMap(n=>['move','eff','loc','vs_vwap','vwap_loc','basis','premium',
  'impulse','volume_move','volume_basis','volume_premium'].map(k=>k+'_'+n)).concat('reprice','index_move','wick');
const check=(ok,msg)=>{if(!ok) throw Error('D7 '+msg)};
const positive=v=>Number.isFinite(v) && v>0;
const value=x=>{
  check((typeof x==='number'||(typeof x==='string' && /^\d+(\.\d+)?$/.test(x))) && positive(+x),'无效量价');
  return +x;
};
const clip=(x,n)=>Math.min(n,Math.max(-n,x));
const ratio=(x,d)=>d===0?0:x/d;
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&b.every((v,i)=>a[i]===v);

function validate(model) {
  check(model?.version==='V23-D7' && model.venue==='okx' && model.symbol==='BTC-USDT-SWAP'
    && model.trainedThrough===1797379200000 && model.step===step && model.warmup===warmup
    && model.ridge===0.2 && model.halfLife===34560 && model.quantile===.6
    && same(model.windows,windows) && same(model.delays,[0,5]) && same(model.features,names)
    && model.heads?.length===3 && model.heads.every((h,i)=>h.minutes===horizons[i]
      && h.rows===105120-warmup-h.minutes/5-1 && positive(h.cut)
      && h.coef?.length===2 && h.coef.every(row=>Array.isArray(row) && row.length===names.length
        && row.every(Number.isFinite))),'模型不符');
}

// Raw OKX market rows. Never align by list position across endpoints.
export function joinMarket(bars, candles, indices, marks) {
  check(bars?.length===289 && candles?.length===bars.length,'缺少完整收盘');
  const end=bars.at(-1).t;
  function page(rows,n,base) {
    check(Array.isArray(rows)&&rows.length===n,'缺少同所行情');
    const map=new Map();
    for(const r of rows) {
      check(Array.isArray(r) && r.length===(base?9:6) && r.at(-1)==='1','未确认收盘');
      const t=value(r[0])+step;
      const [o,h,l,c]=r.slice(1,5).map(value);
      check(Number.isSafeInteger(t) && t%step===0 && t<=end && t>end-n*step && !map.has(t) &&
        l<=Math.min(o,c) && h>=Math.max(o,c),'时刻或价格不符');
      map.set(t,r);
    }
    return map;
  }
  const main=page(candles,289,true), idx=page(indices,warmup+1,false), mark=page(marks,warmup+1,false);
  return bars.slice(-warmup-1).map(b=>{
    const r=main.get(b.t);
    check(r && ['open','high','low','close'].every((k,i)=>b[k]===value(r[i+1]))
      && value(r[6])===b.volume && idx.has(b.t) && mark.has(b.t),'不同源');
    return {...b,turnover:value(r[7]),index_px:value(idx.get(b.t)[4]),mark_px:value(mark.get(b.t)[4])};
  });
}

export function features(rows) {
  check(rows?.length===warmup+1,'长度不符');
  const end=rows.at(-1).t;
  check(Number.isSafeInteger(end)&&end>0&&end%step===0,'时刻不符');
  for(const [i,b] of rows.entries()) {
    check(b.t===end-(warmup-i)*step && (b.venue??'okx')==='okx'
      && (b.symbol??'BTC-USDT-SWAP')==='BTC-USDT-SWAP'
      && [b.open,b.high,b.low,b.close,b.volume,b.turnover,b.index_px,b.mark_px].every(positive)
      && b.low<=Math.min(b.open,b.close) && b.high>=Math.max(b.open,b.close)
      && b.turnover/b.volume>=b.low-.01 && b.turnover/b.volume<=b.high+.01,'时序或量价不符');
  }
  const last=rows.at(-1), prev=rows.at(-2), close=last.close;
  const basis=b=>10000*(b.close-b.index_px)/b.index_px;
  let vol=0, path=0, sumBasis=0;
  for(let i=1;i<rows.length;i++) {
    vol+=rows[i].volume;
    path+=Math.abs(rows[i].close-rows[i-1].close);
    sumBasis+=basis(rows[i]);
  }
  const unit=Math.max(path/warmup,close/10000), centre=sumBasis/warmup;
  const x=[];
  let hi=0, lo=Infinity, v=0, turnover=0, dist=0, base=0, prem=0;
  for(let w=1;w<=windows.at(-1);w++) {
    const b=rows.at(-w), before=rows.at(-w-1);
    hi=Math.max(hi,b.high);
    lo=Math.min(lo,b.low);
    v+=b.volume;
    turnover+=b.turnover;
    dist+=Math.abs(b.close-before.close);
    base+=basis(b);
    prem+=10000*(b.close-b.mark_px)/b.mark_px;
    if(!windows.includes(w)) continue;
    const delta=close-before.close, scale=unit*Math.sqrt(w);
    const move=clip(delta/scale,4), eff=ratio(delta,dist), vwap=turnover/v;
    const rel=Math.min(4,(v/w)/(vol/warmup))-1, dev=clip(base/w-centre,5), gap=clip(prem/w,3);
    x.push(move,eff,ratio(2*close-hi-lo,hi-lo),clip((close-vwap)/scale,4),
      clip(ratio(2*vwap-hi-lo,hi-lo),1),dev,gap,move*Math.abs(eff),rel*move,rel*dev,rel*gap);
  }
  x.push(clip(basis(last)-basis(prev),5),clip((last.index_px-prev.index_px)/unit,4),
    ratio(close+last.open-last.high-last.low,last.high-last.low));
  check(x.every(Number.isFinite)&&x.length===names.length,'特征异常');
  return x.map(v=>{
    const y=v*1e8, p=Math.floor(y);
    return (y-p===.5 && p%2===0 ? p : Math.round(y))/1e8;
  });
}

export function score(model,rows,asOf) {
  validate(model);
  const x=features(rows);
  const t=rows.at(-1).t;
  check(t>model.trainedThrough && Number.isSafeInteger(asOf) && asOf>=t && asOf<t+step,'未越过训练边界或行情已过期');
  const scores=model.heads.map(h=>h.coef.map(row=>row.reduce((s,w,i)=>s+w*x[i],0)));
  check(scores.flat().every(Number.isFinite),'分数异常');
  return {version:'V23-D7',venue:'okx',t,scores,cuts:model.heads.map(h=>h.cut)};
}

export function decide(d7,ctx,q) {
  check(d7?.version==='V23-D7' && d7.venue==='okx' && Number.isSafeInteger(d7.t) && d7.t>1797379200000
    && d7.t%step===0 && d7.t===ctx?.t && positive(ctx.close)
    && [ctx.limitBp,ctx.last,ctx.quarter,ctx.hour].every(Number.isFinite)
    && ctx.limitBp>=15 && ctx.limitBp<=45 && q?.venue==='okx' && Number.isSafeInteger(q.t)
    && q.t>=d7.t && q.t<d7.t+step && positive(q.price) && d7.cuts?.length===3
    && d7.cuts.every(positive) && d7.scores?.length===3
    && d7.scores.every(row=>row?.length===2 && row.every(Number.isFinite)),'保护输入不符');
  const avg=d7.scores.map(([a,b])=>(a+b)/2);
  const raw=avg.map(Math.sign);
  const reasons=raw.map((s,i)=>{
    if(!s || d7.scores[i].some(x=>Math.sign(x)!==s)) return 'clocks';
    if(Math.abs(avg[i])<d7.cuts[i]) return 'weak';
    const adverse=x=>s*x<=-ctx.limitBp+1e-8;
    if(adverse((q.price/ctx.close-1)*1e4)) return 'quote';
    if(adverse(ctx.last)||(adverse(ctx.quarter)&&adverse(ctx.hour))) return 'trend';
    return 'agree';
  });
  return {version:'V23-G3',d7,raw,reasons,shown:raw.map((s,i)=>reasons[i]==='agree'?s:0)};
}
