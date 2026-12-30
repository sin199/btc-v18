// Frozen V23-L1 direction based only on the last hour, including its starting close.
import {roundEven, units} from "./d6.mjs";

const symbols = {bn:"BTCUSDT", okx:"BTC-USDT-SWAP"};
const digests = {
  bn:"8b9ec1cb42c05e7a3c93362ef469829156a87a635ec131167d48572e4dc73600",
  okx:"2526a2767791adf933ef2009f5a285400ff701e5ff30cf6648a77f94122d20e5",
};
const windows = [1,2,3,6,9,12];
const names = windows.flatMap(n=>["eff","loc","move","vol"].map(k=>k+n)).concat("body");
const cutoff = 1797379200000;

function validate(venue,m) {
  if (!Object.hasOwn(symbols,venue) || m?.venue!==venue || m.symbol!==symbols[venue] ||
      m.version!=="V23-L1" || m.trained_through!==cutoff ||
      m.horizons?.join()!=="30,45,60" || m.features?.join()!==names.join() ||
      m.coef?.length!==3 || !m.coef.every(row=>row.length===25 && row.every(Number.isFinite)))
    throw Error("局部方向模型与市场不符");
}

export async function loadLocal(venue,fetcher=fetch) {
  if (!Object.hasOwn(symbols,venue)) throw Error("不支持的交易所");
  const r = await fetcher(new URL("./local-"+venue+".json",import.meta.url),
    {cache:"no-cache",signal:AbortSignal.timeout(10000)});
  if (!r.ok) throw Error("局部模型暂不可用");
  const data = await r.arrayBuffer();
  const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256",data))]
    .map(b=>b.toString(16).padStart(2,"0")).join("");
  if (hash!==digests[venue]) throw Error("局部模型权重核验失败");
  const m = JSON.parse(new TextDecoder().decode(data));
  validate(venue,m);
  return m;
}

export function predictLocal(venue,bars,exchangeMs,m) {
  validate(venue,m);
  const t = bars.at(-1)?.t;
  if (bars.length<13 || !Number.isSafeInteger(t) || t%300000 || t<=cutoff ||
      !Number.isSafeInteger(exchangeMs) || exchangeMs<t || exchangeMs>=t+300000)
    throw Error("局部方向行情不足或已过期");
  const rows = bars.slice(-13).map((b,i)=>{
    if (b.t!==t-(12-i)*300000 || (b.venue??venue)!==venue ||
        (b.symbol??symbols[venue])!==symbols[venue] ||
        b.low>Math.min(b.open,b.close) || b.high<Math.max(b.open,b.close))
      throw Error("局部方向行情错位");
    return {open:units(b.open),close:units(b.close),high:units(b.high),low:units(b.low),volume:units(b.volume)};
  });
  let dist=0, vol=0, high=-Infinity, low=Infinity;
  const last=rows.at(-1), parts=[];
  for (let n=1;n<=12;n++) {
    const b=rows.at(-n);
    dist+=Math.abs(b.close-rows.at(-n-1).close);
    vol+=b.volume;
    high=Math.max(high,b.high);
    low=Math.min(low,b.low);
    if (windows.includes(n)) parts.push({n,dist,vol,high,low});
  }
  const x=[];
  for (const p of parts) {
    const delta=last.close-rows.at(-p.n-1).close;
    const move=dist ? delta/dist : 0;
    x.push(p.dist ? delta/p.dist : 0, p.high>p.low ? (2*last.close-p.high-p.low)/(p.high-p.low) : 0,
      move,move*Math.min(4,(p.vol/p.n)/(vol/12)));
  }
  x.push(last.high>last.low ? (last.close-last.open)/(last.high-last.low) : 0);
  const rounded=x.map(v=>roundEven(v*1e8)/1e8);
  const scores=m.coef.map(row=>row.reduce((s,w,i)=>s+w*rounded[i],0));
  if (!scores.every(Number.isFinite)) throw Error("局部方向分数异常");
  return {version:m.version,venue,t,scores};
}
