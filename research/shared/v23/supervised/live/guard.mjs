// A price move can only suppress a vote. A new bar and independent model
// confirmation are required for a change of side. Never rewrite a call.
export function contextFor(bars) {
  const recent = bars.slice(-13);
  if (recent.length !== 13 || recent.some((b,i) =>
    !Number.isFinite(b.close) || !Number.isFinite(b.high) || !Number.isFinite(b.low) ||
    !(b.high >= b.close && b.close >= b.low && b.low > 0) ||
    b.t !== recent[0].t+i*300000)) throw Error("方向保护缺少连续收盘");
  const close = recent.at(-1).close;
  const meanRange = recent.slice(1).reduce((s,b)=>s+(b.high-b.low)/b.close,0)*10000/12;
  const limitBp = Math.min(45,Math.max(15,Math.round(meanRange*10)/10));
  const change = n => (close/recent.at(-1-n).close-1)*10000;
  return {t:recent.at(-1).t, close, limitBp, last:change(1), quarter:change(3), hour:change(12)};
}

// Retain the first experiment for the frozen offline comparison.
export const guardFor = (prediction,quote) => decide(prediction,quote,null);
export function guardLocal(prediction, quote) {
  const {local,venue,t} = prediction;
  if (!local || local.version !== "V23-L1" || local.venue !== venue || local.t !== t ||
      !Array.isArray(local.scores) || local.scores.length !== 3 || !local.scores.every(Number.isFinite))
    throw Error("局部方向与本次收盘不匹配");
  return decide(prediction,quote,local);
}

function decide(prediction,quote,local) {
  const {d6,context,venue,t,directions} = prediction;
  if (!context || !d6 || context.t !== t || d6.t !== t || d6.venue !== venue ||
      d6.version !== "V23-D6" || quote.venue !== venue || !Number.isSafeInteger(quote.t) || quote.t < t ||
      !Number.isFinite(quote.price) || quote.price <= 0 || directions?.length !== 3 ||
      !directions.every(x=>x===1 || x===-1) ||
      ![context.last,context.quarter,context.hour,context.limitBp,context.close].every(Number.isFinite) ||
      context.close <= 0 || context.limitBp < 15 || context.limitBp > 45 ||
      d6.scores?.length !== 3 || d6.cuts?.length !== 3 ||
      !d6.scores.every(Number.isFinite) || !d6.cuts.every(x=>Number.isFinite(x) && x>0))
    throw Error("两版方向或起点成交不匹配");
  const {limitBp,close,last,quarter,hour} = context;
  const live = (quote.price/close-1)*10000;
  const proposed = local ? local.scores.map(Math.sign) : directions;
  const reasons = proposed.map((side,i) => {
    if (!side) return "split";
    const adverse = change => side*change <= -limitBp+1e-8;
    if (adverse(live)) return "quote";
    if (adverse(last) || (adverse(quarter) && adverse(hour))) return "trend";
    if (side !== Math.sign(d6.scores[i]) && (!local || side !== directions[i])) return "split";
    return "agree";
  });
  return {version:local?"V23-G2":"V23-G1",d6,limitBp,reasons,...(local && {local}),
    shown:proposed.map((d,i)=>reasons[i]==="agree"?d:0)};
}

export function invalidated(issue, call, trade) {
  return Boolean(issue.guard && call.shown && trade.venue === issue.venue &&
    trade.trade_id > issue.quote.trade_id && trade.t >= issue.firstVisibleAt &&
    call.shown*(trade.price/issue.quote.price-1)*10000 <= -issue.guard.limitBp+1e-8);
}
