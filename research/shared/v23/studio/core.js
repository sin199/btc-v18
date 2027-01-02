"use strict";
const STEP = Ledger.step, H = Ledger.horizons;
const ARCHIVE = DB.tape.map(([t,open,high,low,close,volume])=>({t,open,high,low,close,volume}));
const REPLAY = DB.obs.map((r,i)=>({...r,i,venue:'okx',plan:DB.plans.find(p=>p.t===r.t)}));
const modelCache = new Map();
async function weights(venue) {
  if (modelCache.has(venue)) return modelCache.get(venue);
  if (!['okx','bn'].includes(venue)) throw Error('交易所不支持');
  const embedded = async url => new Response(W[url.pathname.slice(1)]);
  const early = W['early-'+venue+'.json'];
  const sum = await crypto.subtle.digest('SHA-256',new TextEncoder().encode(early));
  if (Array.from(new Uint8Array(sum),v=>v.toString(16).padStart(2,'0')).join('') !== HASH[venue])
    throw Error('条件模型校验失败');
  const [d1,d6,local,c1] = await Promise.all([
    Direction.loadDirection,D6.loadD6,Local.loadLocal,C1.loadConfidence
  ].map(loader=>loader(venue,embedded)));
  const result={d1,d6,local,c1,early:JSON.parse(early)};
  modelCache.set(venue,result);
  return result;
}

function inference(venue,bars,asOf,m) {
  const prediction=Direction.direction(venue,bars,asOf,m.d1);
  prediction.d6=D6.predictD6(venue,bars,asOf,m.d6);
  prediction.local=Local.predictLocal(venue,bars,asOf,m.local);
  prediction.context=Guard.contextFor(bars);
  const tracker=Trend.createTracker(venue);
  let event=null;
  for (const b of bars.slice(-289)) event=tracker({...b,venue},asOf);
  const c=C1.strength(venue,bars,asOf,m.c1);
  return {prediction,event,c};
}

// The archive predates the T9 overlay. Never transform an archived vote.
function protect({prediction,event},q) {
  const guard={...Guard.guardLocal(prediction,q),context:prediction.context};
  if (event && guard.shown.some(s=>s*event.side<0)) {
    guard.protection={...event,original:guard.shown.slice()};
    guard.reasons=guard.reasons.map((r,i)=>guard.shown[i]*event.side<0?'conflict':r);
    guard.shown=guard.shown.map(s=>s*event.side<0?0:s);
  }
  return {...prediction,guard};
}

function asOfRow(r,now) {
  if (!r || r.missing) return r;
  const calls=r.calls.map(c=>{
    if (c.end && c.end<=now) return c;
    const {truth,end,end_id,end_price,...known}=c;
    return known;
  });
  const plan=r.plan && r.plan.open_at>now ?
    {...r.plan,opening:null,status:'pending_open'} : r.plan;
  return {...r,calls,plan};
}
function replay(i) {
  const r=REPLAY[i], now=r.issued || r.t;
  return {now,venue:'okx',bars:ARCHIVE.filter(b=>b.t<=r.t),price:r.price,
    row:asOfRow(r,now),rows:REPLAY.slice(0,i+1).map(x=>asOfRow(x,now))};
}
function activeSide(c) { return c && !c.withdrawn ? c.g2 : 0; }
function band(c,venue) {
  if (!activeSide(c)) return null;
  const key=c.group==='split'?'split':c.level;
  return DB.bands[venue==='okx'?'okx-year':'bn-hold90'].scores[c.h].counts[key];
}
function limitPrice(row,side) {
  if (!side || !row?.price || !row.limit) return null;
  const x=row.price*(1-side*row.limit/10000);
  return (side>0 ? Math.floor(10*x+1e-7) : Math.ceil(10*x-1e-7))/10;
}
function net(row,c,fee=7) {
  if (!c?.g2 || !c.end_price) return null;
  const ratio=c.end_price/row.price;
  return c.g2*(ratio-1)*10000-fee*(1+ratio);
}
function statistics(rows,j,fee=7) {
  const s={issued:0,shown:0,n:0,hits:0,d1:0,selected:0,correct:0,positive:0,sum:0};
  for (const row of rows) {
    const c=row.calls?.[j];
    if (!c) continue;
    s.issued++;
    if (!c.g2) continue;
    s.shown++;
    if (!c.end_price) continue;
    s.n++;
    s.hits+=Number(c.g2===c.truth);
    s.d1+=Number(c.d1===c.truth);
    if (c.group==='select') { s.selected++; s.correct+=Number(c.g2===c.truth); }
    const v=net(row,c,fee);
    s.positive+=Number(v>0);
    s.sum+=v;
  }
  return s;
}
function aggregate(bars,minutes) {
  const period=minutes*60000;
  const output=[];
  let bucket=[],close;
  for(const b of bars) {
    const end=Math.ceil(b.t/period)*period;
    if (end!==close) {close=end;bucket=[];}
    bucket.push(b);
    if (b.t===close && bucket.length===minutes/5)
      output.push({t:close,open:bucket[0].open,high:Math.max(...bucket.map(x=>x.high)),
        low:Math.min(...bucket.map(x=>x.low)),close:b.close,volume:bucket.reduce((n,x)=>n+x.volume,0)});
  }
  return output;
}
