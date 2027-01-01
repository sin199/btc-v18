// Price history only. W is an optional comparison, never an input to classification.
const STEP = 300000;
const EPS = 1e-8; // basis points, same threshold tolerance as the live guard
const labels = Object.freeze({
  "strong-up": "强上涨", "strong-down": "强下跌",
  pullback: "上涨中回撤", rebound: "下跌中反弹",
  range: "窄幅", up: "一般上涨", down: "一般下跌"
});

/**
 * Exactly 13 consecutive closed 5m bars in close-time order, from one market.
 * Live callers supply asOf (exchange ms). Without it the caller certifies closure.
 * quarter, hour and limitBp are basis points. side is W for a single horizon.
 */
export function currentMove(bars, {asOf, side = 0} = {}) {
  if (![-1, 0, 1].includes(side)) throw Error("方向必须为 1、0 或 -1");
  if (!Array.isArray(bars) || bars.length !== 13) throw Error("需要 13 根五分钟收盘");
  for (const [i, b] of bars.entries()) {
    if (!Number.isSafeInteger(b?.t) || b.t <= 0 || b.t % STEP ||
        (i && b.t !== bars[i - 1].t + STEP) ||
        b.venue !== bars[0].venue || b.symbol !== bars[0].symbol ||
        ![b.open, b.high, b.low, b.close, b.volume].every(x => Number.isFinite(x) && x > 0) ||
        b.low > Math.min(b.open, b.close) || b.high < Math.max(b.open, b.close))
      throw Error("行情时间、来源或量价不一致");
  }
  const {t, close} = bars[12];
  if (asOf !== undefined && (!Number.isSafeInteger(asOf) || asOf < t || asOf >= t + STEP))
    throw Error("走势行情尚未收盘或已过期");

  // Same computation as supervised/live/guard.mjs contextFor. The oldest
  // close anchors the hour but its range is outside the 12-bar window.
  const range = bars.slice(1).reduce((s,b) => s + (b.high-b.low)/b.close, 0)*10000/12;
  const quarter = (close/bars[9].close - 1)*10000;
  const hour = (close/bars[0].close - 1)*10000;
  if (![range, quarter, hour].every(Number.isFinite)) throw Error("无法计算走势变化");
  const limitBp = Math.min(45, Math.max(15, Math.round(range*10)/10));
  const strong = Math.abs(hour) + EPS >= 2*limitBp && quarter*hour > 0;
  let kind;
  if (strong) kind = hour > 0 ? "strong-up" : "strong-down";
  else if (Math.max(Math.abs(quarter), Math.abs(hour)) + EPS < limitBp) kind = "range";
  else if (quarter*hour < 0) kind = hour > 0 ? "pullback" : "rebound";
  else kind = (hour || quarter) > 0 ? "up" : "down";

  const direction = kind === "range" || quarter*hour < 0 ? 0 : Math.sign(hour || quarter);
  const against = side*direction < 0;
  const warning = against
    ? "原判断与已发生的" + labels[kind] + "相反，若走势延续，原判断可能出错。"
    : "";
  return Object.freeze({t, close, quarter, hour, limitBp, kind, label: labels[kind],
    direction, strong, against, warning, note: "仅描述已收盘走势，不预测未来方向。"});
}
