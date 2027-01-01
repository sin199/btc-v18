import {direction} from "./direction.mjs";
import {predictD6} from "./d6.mjs";
import {predictLocal} from "./local.mjs";
import {guardLocal,contextFor} from "./guard.mjs";
import {createTracker,compare} from "./trend.mjs";
import {currentMove} from "./now.mjs";

export function analyse(venue,bars,at,models) {
  if (!["okx","bn"].includes(venue) || bars.length!==289) throw Error("需要同所 289 根已收盘行情");
  const x=bars.map(b=>{
    if(b.venue!==undefined && b.venue!==venue) throw Error("交易所不匹配");
    return {...b,venue};
  });
  const [a,b,c]=models, last=x.at(-1);
  const d=direction(venue,x,at,a);
  d.d6=predictD6(venue,x,at,b);
  d.local=predictLocal(venue,x,at,c);
  d.context=contextFor(x);
  const g=guardLocal(d,{venue,t:last.t,price:last.close});
  const track=createTracker(venue);
  let active;
  for (const bar of x) active=track(bar,at);
  const move=currentMove(x.slice(-13),{asOf:at});
  const calls=g.shown.map((side,i)=>{
    const w=compare(side,active).w;
    const against=w*move.direction<0;
    let text=side?"走势冲突，已暂停":g.reasons[i]==="trend"?"逆向幅度超限":"模型分歧";
    if(w) text=against?(w===1?"逆势猜反弹":"逆势猜回落"):move.direction?"顺势延续":"趋势不清晰";
    return {w,against,text,h:d.horizons[i],g2:side};
  });
  return {move,calls,prices:x.slice(-49).map(r=>r.close)};
}
