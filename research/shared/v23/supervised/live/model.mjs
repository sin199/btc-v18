// Frozen V23-early-1 inference. The following function is copied from ../../forward/features.js.
// Mirror supervised/core.py features(b).iloc[-1]. The caller checks venue and finality.
export function features(bars, names) {
  const day = 288, step = 300000;
  if (!Array.isArray(bars) || bars.length !== day + 1) throw Error('需要连续 289 根五分钟线');
  const returns = [];
  for (let i = 0; i <= day; i++) {
    const {t, open, high, low, close, volume} = bars[i] || {};
    if (!Number.isSafeInteger(t) || t <= 0 || t % step || (i && t !== bars[i - 1].t + step) ||
        ![open, high, low, close, volume].every(Number.isFinite) || low <= 0 || volume <= 0 ||
        low > Math.min(open, close) || high < Math.max(open, close)) {
      throw Error('五分钟行情有缺口、错序或量价异常');
    }
    if (i) returns.push((Math.log(close) - Math.log(bars[i - 1].close)) * 1e4);
  }
  const {t, open, high, low, close, volume} = bars[day];
  const width = Math.max(high - low, 1e-8);
  const f = Object.assign(Object.create(null), {
    body: (close - open) / width,
    upper: (high - Math.max(open, close)) / width,
    lower: (Math.min(open, close) - low) / width,
    vol_change: Math.log(volume / bars[day - 1].volume)
  });
  function sum(xs) {
    let total = 0, error = 0;
    for (const x of xs) {
      const y = x - error, next = total + y;
      error = (next - total) - y;
      total = next;
    }
    return total;
  }
  const meanVolume = n => sum(bars.slice(-n).map(b => b.volume)) / n;
  const reference = meanVolume(day);
  for (const n of [1, 3, 6, 12, 36, 72, day]) {
    const group = bars.slice(-n), r = returns.slice(-n);
    const top = Math.max(...group.map(b => b.high));
    const bottom = Math.min(...group.map(b => b.low));
    if (n === 3) {
      f.up_gap = (top / close - 1) * 1e4;
      f.down_gap = (1 - bottom / close) * 1e4;
    }
    f['ret' + n] = (close / bars[day - n].close - 1) * 1e4;
    f['range' + n] = (top - bottom) / close * 1e4;
    f['loc' + n] = (2 * close - top - bottom) / Math.max(top - bottom, 1e-8);
    f['rms' + n] = Math.sqrt(sum(r.map(x => x * x)) / n);
    f['eff' + n] = sum(r) / Math.max(sum(r.map(Math.abs)), 1e-8);
    if (n < day) f['volume' + n] = Math.log(meanVolume(n) / reference);
  }
  for (const [period, key] of [[day, 'day'], [7 * day, 'week']]) {
    const phase = ((t / step) % period) * 2 * Math.PI / period;
    f[key + '_sin'] = Math.sin(phase);
    f[key + '_cos'] = Math.cos(phase);
  }
  if (!Array.isArray(names) || names.length !== 51 || new Set(names).size !== 51) {
    throw Error('特征名称缺失或重复');
  }
  return names.map(key => {
    const scaled = f[key] * 1e6;
    if (!Number.isFinite(scaled)) throw Error('未知特征或数值异常');
    // pandas rounds half-even, whereas Math.round alone rounds ties toward +infinity.
    const a = Math.floor(scaled);
    return (scaled - a === 0.5 && a % 2 === 0 ? a : Math.round(scaled)) / 1e6;
  });
}

const STEP = 300000, DAY = 288 * STEP, EPS = 1e-8;
const SYMBOL = {bn: 'BTCUSDT', okx: 'BTC-USDT-SWAP'};
const RULE = {
  step_ms: STEP, warmup: 288, deadline_bars: 12, lead_min_bars: 3, direction_bp: 35,
  target_bp: 45, stop_min_bp: 15, stop_max_bp: 45, deviation_bp: 15,
  wait_bars: 1, budget: 3, spacing_bars: 6, quantile: .98,
  day: 'UTC candle open', clock: 'T=closed_at_ms; entry=T+5m; end=T+60m'
};

function validate(venue, bars, now, model) {
  if (!Object.hasOwn(SYMBOL, venue) || model?.venue !== venue || model.symbol !== SYMBOL[venue] ||
      model.version !== 'V23-early-1' || model.method !== 'boost' ||
      model.score_order?.join() !== 'long,short' ||
      !Number.isSafeInteger(model.calibration_end) ||
      !Object.entries(RULE).every(([k, v]) => model.clock?.[k] === v) ||
      model.cuts?.length !== 2 || !model.cuts.every(x => Number.isFinite(x) && x > 0)) {
    throw Error('冻结模型的交易所、时钟或门槛不匹配');
  }
  for (const key of ['direction', '1', '-1']) {
    const head = model.heads?.[key], direction = key === 'direction';
    if (head?.classes?.join() !== (direction ? '-1,0,1' : '0,1') ||
        head.bias?.length !== (direction ? 3 : 1) || head.trees?.length !== head.bias.length ||
        !head.bias.every(Number.isFinite) || !head.trees.every(trees => trees.length === 80)) {
      throw Error('冻结模型的树或类别不完整');
    }
  }
  if (!Number.isSafeInteger(now) || !Array.isArray(bars) || bars.length < 289) {
    throw Error('交易所时间无效或五分钟历史不足');
  }
  for (let i = 0; i < bars.length; i++) {
    const {t, open, high, low, close, volume, venue: source} = bars[i] || {};
    if ((source !== undefined && source !== venue) || !Number.isSafeInteger(t) ||
        t <= 0 || t % STEP || (i && t !== bars[i-1].t + STEP) ||
        ![open, high, low, close, volume].every(Number.isFinite) || volume <= 0 ||
        low <= 0 || low > Math.min(open, close) || high < Math.max(open, close)) {
      throw Error('五分钟行情来源不符、时间不连续或量价异常');
    }
  }
  const t = bars.at(-1).t;
  if (t > now || now >= t + STEP || t <= model.calibration_end) {
    throw Error('最新收盘尚未完成、行情已过期或时间早于模型冻结边界');
  }
}

function probability(head, x) {
  const raw = head.bias.slice();
  for (let k = 0; k < raw.length; k++) {
    for (const tree of head.trees[k]) {
      // Frozen depth-three trees use self-loops for shallower leaves.
      let node = tree[0];
      for (let level = 0; level < 3; level++) {
        node = tree[x[node[0]] <= node[1] ? node[2] : node[3]];
      }
      raw[k] += node[4];
    }
  }
  if (raw.length === 1) raw.unshift(0);
  const peak = Math.max(...raw);
  const weights = raw.map(value => Math.exp(value - peak));
  const sum = weights.reduce((a,b) => a+b, 0);
  if (!Number.isFinite(sum) || sum <= 0) throw Error('模型得分异常');
  return weights.map(w => w / sum);
}

function score(model, window) {
  const x = features(window, model.features);
  const direction = probability(model.heads.direction, x);
  const scores = {};
  const ratios = [1,-1].map((side, j) => {
    const early = direction[2 - 2*j];
    const entry_given_early = probability(model.heads[side], x)[1];
    const joint = early * entry_given_early, cut = model.cuts[j];
    scores[model.score_order[j]] = {early, entry_given_early, joint, cut};
    return joint / cut;
  });
  const candidate = Math.max(...ratios) >= 1 ? Math.sign(ratios[0] - ratios[1]) : 0;
  return {candidate, scores};
}

function plan(bars, side) {
  const {t, close: reference} = bars.at(-1), last = bars.slice(-3);
  const edge = side === 1 ? Math.min(...last.map(b => b.low)) : Math.max(...last.map(b => b.high));
  const risk = Math.max(15, Math.min(45, side * (1 - edge / reference) * 1e4));
  const stop = reference * (1 - side * risk / 1e4);
  const lo = reference * (1 - .0015), hi = reference * (1 + .0015);
  return {
    side, reference, stop, lower: side === 1 ? Math.max(lo, stop) : lo,
    upper: side === -1 ? Math.min(hi, stop) : hi,
    lower_open: side === 1 && Math.abs(stop - lo) <= EPS,
    upper_open: side === -1 && Math.abs(stop - hi) <= EPS,
    wait_start: t, entry_open_ms: t + STEP, deadline_ms: t + 12*STEP,
    target_move_bp: 45, cancel_on_wait_touch: true
  };
}

// t is the candle CLOSE. Day limits use UTC candle OPEN, so 00:00 belongs to yesterday.
export function latest(venue, bars, exchangeMs, model) {
  validate(venue, bars, exchangeMs, model);
  const t = bars.at(-1).t, day = Math.floor((t - STEP) / DAY);
  const anchor = Math.max((day - 1) * DAY, model.calibration_end) + STEP;
  const cache = new Map();
  function at(i) {
    if (!cache.has(i)) cache.set(i, score(model, bars.slice(i-288, i+1)));
    return cache.get(i);
  }

  // Five quiet bars after a day boundary make any previous cooldown irrelevant.
  let start = -1, found = false;
  for (let i = bars.length-1; i >= 288; i--) {
    const close = bars[i].t;
    if ((close - STEP) % DAY || close > anchor || close <= model.calibration_end) continue;
    found = true;
    let quiet = true;
    for (let j = i; j < Math.min(i+5, bars.length); j++) {
      if (at(j).candidate) { quiet = false; break; }
    }
    if (quiet || close - STEP === model.calibration_end) { start = i; break; }
  }
  if (start < 0) throw Error(found ? '跨日冷却状态不确定，需要更早的行情' :
    '历史不足，需要预热 288 根、前一完整 UTC 日及当日行情');

  let used = 0, last = start - 6, side = 0, reason;
  for (let i = start; i < bars.length; i++) {
    if ((bars[i].t - STEP) % DAY === 0) used = 0;
    const {candidate} = at(i);
    side = 0;
    if (!candidate) reason = 'below_or_tie';
    else if (i - last < 6) reason = 'cooldown';
    else if (used >= 3) reason = 'quota';
    else {
      reason = 'sent';
      side = candidate;
      last = i;
      used++;
    }
  }
  return {
    venue, symbol: SYMBOL[venue], version: model.version, t, observed_ms: exchangeMs,
    age_ms: exchangeMs - t, valid_before: t + STEP, side, reason,
    decision: side ? 'conditional' : 'watch', scores: at(bars.length-1).scores,
    plan: side ? plan(bars, side) : null
  };
}

// The caller verifies the timestamp and provenance of the first opening trade.
export function checkOpen(signal, venue, waiting, price, openMs) {
  const p = signal?.plan;
  if (!p || signal.venue !== venue || !waiting ||
      (waiting.venue !== undefined && waiting.venue !== venue) ||
      openMs !== p.entry_open_ms || waiting.t !== openMs ||
      !(signal.t <= signal.observed_ms && signal.observed_ms < openMs)) {
    throw Error('入场计划、交易所或开盘时间不匹配');
  }
  const {low, high} = waiting;
  if (![price, low, high].every(Number.isFinite) || low <= 0 || high < low || price <= 0) {
    throw Error('等待期价格无效');
  }
  const s = p.side;
  if (s * ((s === 1 ? low : high) - p.stop) <= EPS) return 'wait_stop';
  if (s * (price - p.stop) <= EPS) return 'open_stop';
  if (Math.abs(price - p.reference) > p.reference * .0015 + EPS) return 'deviation';
  return 'filled';
}
