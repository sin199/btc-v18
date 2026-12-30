// Parallel C1 evidence. G2 first impressions and the existing V23 entry ledger are immutable.
import {roundEven} from "./d6.mjs";
const STEP=300000, DAY=288*STEP, EPS=1e-8, CUTOFF=1797379200000;
const windows=[1,3,6,12,24,48,96,288];
const symbols={okx:"BTC-USDT-SWAP",bn:"BTCUSDT"};
const hashes={okx:"a8e99d012c91efdb71f736b9506edf239daf5677b2a359f77de865fd4cd0b557",bn:"015ce1396ed35cc4490ef8244827794ae23de277c85c5b97e03c4fed646d495b"};
const fields=windows.flatMap(n=>["move","loc","dist","eff"].map(k=>k+n)).concat(
  windows.slice(0,6).flatMap(n=>["vol","risk","edge","stretch","flow","wick","impact"].map(k=>k+n)));
const round=(x,n=1e6)=>roundEven(x*n)/n;
const clip=(x,r)=>Math.min(r,Math.max(-r,x));
const check=(ok,why)=>{if(!ok) throw Error(why);};

function checkModel(venue,model) {
  const vector=(x,n)=>Array.isArray(x)&&x.length===n&&x.every(Number.isFinite);
  check(Object.hasOwn(symbols,venue)&&model?.version==="V23-C1"&&model.venue===venue&&
    model.symbol===symbols[venue]&&model.trained_through===CUTOFF&&
    model.horizons?.join()==="30,45,60"&&model.widths?.join()===windows.join()&&
    model.features?.join()===fields.join()&&model.coef?.length===3&&model.cuts?.length===3&&
    model.coef.every(a=>vector(a,fields.length))&&
    model.cuts.every(a=>vector(a,4)&&a.every((v,i)=>v>0&&(!i||v>a[i-1])))&&
    ["p90","p98","p90_range","p98_range"].includes(model.gate),"C1 权重或观察时钟不匹配");
}

export async function loadConfidence(venue,fetcher=fetch) {
  check(Object.hasOwn(symbols,venue),"C1 交易所无效");
  const res=await fetcher(new URL("./c1-"+venue+".json",import.meta.url),
    {cache:"no-cache",signal:AbortSignal.timeout(10000)});
  check(res.ok,"C1 校准资料暂不可用");
  const bytes=await res.arrayBuffer();
  const digest=await crypto.subtle.digest("SHA-256",bytes);
  const actual=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
  check(actual===hashes[venue],"C1 校准资料校验失败");
  const model=JSON.parse(new TextDecoder().decode(bytes));
  checkModel(venue,model);
  check(model.reference?.length===2&&typeof model.entry_support==="boolean","C1 参考样本缺失");
  function seal(x) {
    if (x && typeof x==="object") {
      Object.values(x).forEach(seal);
      Object.freeze(x);
    }
  }
  seal(model);
  return model;
}

function prepared(venue,bars,now,model) {
  checkModel(venue,model);
  check(Array.isArray(bars)&&bars.length>=289,"C1 缺少已确认行情");
  const t=bars.at(-1).t;
  check(Number.isSafeInteger(now)&&t>CUTOFF&&now>=t&&now<t+STEP,"C1 收盘已过期或尚未确认");
  return bars.map((b,i)=>{
    check(b&&[b.open,b.high,b.low,b.close,b.volume].every(Number.isFinite)&&
      Number.isSafeInteger(b.t)&&b.t>0&&b.t%STEP===0&&b.t===t-(bars.length-1-i)*STEP&&
      (b.venue===undefined||b.venue===venue)&&(b.symbol===undefined||b.symbol===symbols[venue])&&
      b.volume>0&&b.low>0&&b.low<=Math.min(b.open,b.close)&&
      b.high>=Math.max(b.open,b.close),"C1 行情缺口或来源异常");
    return [Math.log(b.close)*1e4, Math.log(b.high)*1e4,Math.log(b.low)*1e4,b.volume];
  });
}

// Build only backward-looking windows at the chosen close.
function one(data,i,model) {
  const c=data[i][0], base=[], interactions=[], points=[];
  let v=0, mid=0, power=0, dist=0, top=-Infinity, bot=Infinity, j=0;
  for (let n=1;n<=288;n++) {
    const [price,hi,lo,vol]=data[i+1-n], diff=price-data[i-n][0];
    power+=diff*diff;
    dist+=Math.abs(diff);
    v+=vol;
    mid+=(2*price+hi+lo)/4*vol;
    top=Math.max(top,hi);
    bot=Math.min(bot,lo);
    if(n!==windows[j]) continue;
    const move=c-data[i-n][0], scale=Math.sqrt(Math.max(n,power));
    const loc=(2*c-top-bot)/Math.max(1,top-bot);
    const pos=clip(move/scale,4), gap=clip((c-mid/v)/scale,4), eff=move/Math.max(1,dist);
    base.push(pos,loc,gap,eff);
    if(n<=48) points.push({n,loc,pos,gap,eff,scale,vol:v/n});
    j++;
  }
  const ref=Math.sqrt(Math.max(1,power/288));
  for(const {n,loc,pos,gap,eff,scale,vol} of points) {
    const intensity=clip(Math.log(vol/(v/288)),3);
    const risk=clip(Math.log(scale/(Math.sqrt(n)*ref)),3);
    interactions.push(pos*intensity,pos*risk,loc**3,gap*Math.abs(gap),pos*Math.abs(eff),
      (loc-eff)*intensity,Math.tanh(gap)*(risk-intensity));
  }
  const x=base.concat(interactions).map(z=>round(z));
  const scores=model.coef.map(row=>row.reduce((sum,w,k)=>sum+w*x[k],0));
  check(scores.every(Number.isFinite),"C1 分数无效");
  const levels=scores.map((s,j)=>model.cuts[j].filter(bound=>Math.abs(s)>=bound).length);
  return {scores,levels};
}

export function strength(venue,bars,asOf,model) {
  const segment=bars.slice(-289), data=prepared(venue,segment,asOf,model);
  return {version:"V23-C1",venue,t:segment.at(-1).t,...one(data,data.length-1,model)};
}

export function classify(c,guard) {
  check(c?.version==="V23-C1" && guard?.version==="V23-G2"&&guard.d6.venue===c.venue&&
    guard.d6.t===c.t&&guard.shown.length===3&&guard.shown.every(s=>[-1,0,1].includes(s))&&
    c.scores.length===3&&c.scores.every(Number.isFinite)&&c.levels.length===3&&
    c.levels.every(v=>Number.isInteger(v)&&v>=0&&v<=4),"C1 方向缺少同刻确认");
  return guard.shown.map((s,i)=>!s?"quiet":s*c.scores[i]<=0?"split":
    c.levels[i]>=3?"select":c.levels[i]===2?"aligned":"weak");
}

export function band(bars,side) {
  check(side===1||side===-1,"C1 计划缺少方向");
  const last=bars.slice(-3), {t,close:reference}=last.at(-1);
  const edge=side>0?Math.min(...last.map(b=>b.low)):Math.max(...last.map(b=>b.high));
  const risk=Math.max(15,Math.min(45,side*(1-edge/reference)*10000));
  const stop=reference*(1-side*risk/10000);
  const lower=reference*(1-.0015),upper=reference*(1+.0015);
  return {side,reference,lower,upper,stop,lower_open:side===1&&Math.abs(lower-stop)<=EPS,
    upper_open:side===-1&&Math.abs(upper-stop)<=EPS,wait_start:t,entry_open_ms:t+STEP,
    deadline_ms:t+12*STEP,target_move_bp:45,cancel_on_wait_touch:true};
}

// Quota is based on raw marks before G2 confirmation, so no prior browser session is needed.
export function candidate(venue,bars,asOf,model,guard) {
  const now=bars.at(-1).t;
  const n=((now-STEP)%DAY)/STEP;
  const input=bars.slice(-(289+11+n)), data=prepared(venue,input,asOf,model);
  check(data.length===289+11+n,"C1 缺少跨日冷却历史");
  let last=-100,used=0,record;
  const minLevel=model.gate.startsWith("p98")?4:3;
  for(let i=288;i<data.length;i++) {
    const r=one(data,i,model);
    const meanRange=round(input.slice(i-11,i+1).reduce((s,b)=>s+(b.high-b.low)/b.close,0)*1e4/12);
    const strong=r.levels[0]>=minLevel, aligned=r.scores[0]*r.scores[1]>0;
    const rangeOK=!model.gate.endsWith("range")||meanRange>=15;
    const raw=strong&&aligned&&rangeOK;
    const spaced=raw&&i-last>=12;
    if(raw) last=i;
    if(spaced&&i>=288+11) used++;
    if(i===data.length-1) {
      const c={version:"V23-C1",venue,t:now,...r};
      const groups=classify(c,guard);
      const reason=!strong?"strength":!aligned?"alignment":!rangeOK?"range":
        !spaced?"spacing":used>3?"quota":groups[0]!=="select"?"guard":"admitted";
      const side=reason==="admitted"?guard.shown[0]:0;
      record={...c,groups,meanRange,used,reason,side,plan:side?band(input,side):null};
    }
  }
  return record;
}
