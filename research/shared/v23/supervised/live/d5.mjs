// V23-D5. Mirrors ../../d5/d5_model.py for the same 289 confirmed candles as D1.
const markets = {okx:"BTC-USDT-SWAP", bn:"BTCUSDT"};
const hashes = {
  okx:"c286bfca47929d90f32ddddde19dd0e21eb7e9b047a1462ca85c3e53827f1374",
  bn:"1c5653f2e08e06f86582f5839806ea33a08cac4918633861ec8475e72c95e287",
};
const cutoff = 1797379200000, step = 300000;
// Per-market and per-horizon release decisions in ../../d5/results.
// A strong individual margin and a highlighted consensus are separate tests.
const policy = {
  okx:{primary:"D5", highlight:[true,true,false], emphasize:[false,true,false],
    cuts:[0.07694082507451,0.07430205932733477,0.07196016243927206]},
  bn:{primary:"D1", highlight:[true,true,true], emphasize:[true,true,true],
    cuts:[0.07264080502955315,0.07042731867883356,0.0682442732869154]},
};
export const primaryModel = venue => policy[venue].primary;
export const hasHighlight = (venue,i) => policy[venue].highlight[i];

// Reconstruct on read, never infer D5 for a legacy D1 issue.
export function pairFor(venue,t,record) {
  if (record===undefined) return undefined;
  const valid = xs=>Array.isArray(xs) && xs.length===3;
  if (!Object.hasOwn(policy,venue) || record?.version!=="V23-D5" || record.t!==t ||
      record.venue!==venue || t<=cutoff || !valid(record.scores) || !valid(record.cuts) ||
      !valid(record.directions) || !valid(record.strong) ||
      ![0,1,2].every(i=>Number.isFinite(record.scores[i]) && record.cuts[i]===policy[venue].cuts[i] &&
        record.directions[i]===(record.scores[i]>0?1:-1) &&
        record.strong[i]===(Math.abs(record.scores[i])>=record.cuts[i]))) {
    throw Error("D5 记录的市场、时点或分数不符");
  }
  return {version:record.version,venue,t,scores:record.scores.slice(),cuts:record.cuts.slice(),
    directions:record.directions.slice(),strong:record.strong.slice()};
}

export function decision(venue,i,original,pair) {
  if (!pair) return {model:"D1", direction:original, highlight:false};
  const p=policy[venue], alt=pair.directions[i], same=original===alt;
  return {model:p.primary, direction:p.primary==="D5"?alt:original, d5:alt, same,
    highlight:p.highlight[i] && same && pair.strong[i], strong:p.emphasize[i] && pair.strong[i]};
}
const windows = [1,3,6,12,24,48,96,288];
const keys = (sizes,names) => sizes.flatMap(n=>names.map(k=>k+n));
const names = [
  ...keys(windows, ["move","loc","dist","eff"]),
  ...keys(windows.slice(0,6), ["volume","risk","edge","stretch","shape"]),
];
const clamp = (x, n) => Math.max(-n, Math.min(x, n));
const round = x => {
  const n=x*1e6, low=Math.floor(n);
  return (n-low===.5 && low%2===0 ? low : Math.round(n))/1e6;
};

function validate(venue, m) {
  if (!Object.hasOwn(markets,venue) || m?.venue!==venue || m.symbol!==markets[venue] ||
      m.version!=="V23-D5" || m.trained_through!==cutoff || m.model!=="recent" ||
      m.horizons?.join()!=="30,45,60" || m.features?.join()!==names.join() ||
      m.cuts?.length!==3 || !m.cuts.every((c,i)=>c===policy[venue].cuts[i]) ||
      m.coef?.length!==3 || !m.coef.every(row=>row.length===names.length && row.every(Number.isFinite))) {
    throw Error("D5 模型或市场不符");
  }
}

export async function loadD5(venue, fetcher=fetch) {
  if (!Object.hasOwn(markets,venue)) throw Error("不支持的交易所");
  const response = await fetcher(new URL("./d5-"+venue+".json",import.meta.url), {
    cache:"no-cache", credentials:"omit", redirect:"error", signal:AbortSignal.timeout(4000)
  });
  if (!response.ok) throw Error("D5 权重暂不可用");
  const bytes = await response.arrayBuffer();
  const hash = await crypto.subtle.digest("SHA-256",bytes);
  const hex = Array.from(new Uint8Array(hash), n=>n.toString(16).padStart(2,"0")).join("");
  if (hex!==hashes[venue]) throw Error("D5 权重校验失败");
  const m = JSON.parse(new TextDecoder().decode(bytes));
  validate(venue,m);
  return m;
}

export function inputs(venue, bars) {
  if (!Object.hasOwn(markets,venue) || !Array.isArray(bars) || bars.length!==289) {
    throw Error("D5 需要同所 289 根闭合行情");
  }
  const prices = bars.map((b,i)=>{
    const {t,open,high,low,close,volume} = b || {};
    if ((b?.venue!==undefined && b.venue!==venue) || !Number.isSafeInteger(t) || t<=0 || t%step ||
        (i && t!==bars[i-1].t+step) || ![open,high,low,close,volume].every(Number.isFinite) ||
        low<=0 || volume<=0 || low>Math.min(open,close) || high<Math.max(open,close)) {
      throw Error("D5 行情时间、市场或量价异常");
    }
    const h=Math.log(high)*1e4, l=Math.log(low)*1e4, c=Math.log(close)*1e4;
    return {h,l,c,v:volume,value:(2*c+h+l)*volume/4};
  });
  // One pass. The oldest bar supplies the previous close, never extra volume.
  const current = prices[288].c, basic=[], aux=[], groups=[];
  let top=-Infinity, bottom=Infinity, square=0, length=0, volume=0, value=0;
  for (let n=1; n<=288; n++) {
    const row=prices[289-n], prior=prices[288-n].c, r=row.c-prior;
    top=Math.max(top,row.h);
    bottom=Math.min(bottom,row.l);
    square+=r*r;
    length+=Math.abs(r);
    volume+=row.v;
    value+=row.value;
    if (!windows.includes(n)) continue;
    const scale=Math.sqrt(Math.max(n,square)), diff=current-prior;
    const move=clamp(diff/scale,4), loc=(2*current-top-bottom)/Math.max(1,top-bottom);
    const dist=clamp((current-value/volume)/scale,4), eff=diff/Math.max(1,length);
    basic.push(move,loc,dist,eff);
    if (n<=48) groups.push({n,scale,move,loc,dist,eff,vol:volume/n});
  }
  const dailyRms=Math.sqrt(Math.max(1,square/288));
  for (const {n,scale,move,loc,dist,eff,vol} of groups) {
    aux.push(clamp(Math.log(vol/(volume/288)),3)*move,
      clamp(Math.log(scale/(Math.sqrt(n)*dailyRms)),3)*move,
      loc**3, dist*Math.abs(dist), move*Math.abs(eff));
  }
  const x = [...basic,...aux].map(round);
  if (!x.every(Number.isFinite)) throw Error("D5 特征数值异常");
  return x;
}

export function predictD5(venue,bars,exchangeMs,model) {
  validate(venue,model);
  if (!Array.isArray(bars)) throw Error("D5 行情缺失");
  const window=bars.slice(-289), x=inputs(venue,window), t=window.at(-1).t;
  if (!Number.isSafeInteger(exchangeMs) || t<=cutoff || exchangeMs<t || exchangeMs>=t+step) {
    throw Error("D5 行情过期或未收盘");
  }
  const scores=model.coef.map(row=>row.reduce((s,c,i)=>s+c*x[i],0));
  if (!scores.every(Number.isFinite)) throw Error("D5 分数异常");
  return {venue,t,version:model.version,scores,cuts:model.cuts.slice(),
    directions:scores.map(s=>s>0?1:-1),strong:scores.map((s,i)=>Math.abs(s)>=model.cuts[i])};
}
