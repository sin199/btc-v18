// Browser counterpart of ../../d6/train_d6.py. Scores are signed, not probabilities.
const symbols = {bn: 'BTCUSDT', okx: 'BTC-USDT-SWAP'};
const digests = {
  bn: 'b702174ae1c2cb81766ff11f9c55ef31c02d56581af6cb34ee758308cec5c535',
  okx: '42f61d68ce5762d48b9b7ef5167c0ec22435a4352e283e96dc730f627506a6f0'
};
const STEP = 300000, DAY = 288, TRAIN_END = 1797379200000;
const windows = [3, 6, 12, 36, 72];
const names = windows.flatMap(n =>
  ['z', 'eff', 'loc', 'z_eff', 'z_abs', 'z_vol'].map(s => s + n)
).concat('body', 'hour');

function validate(venue, model) {
  const matches = (xs, expected) => Array.isArray(xs) && xs.length === expected.length &&
    expected.every((value, i) => xs[i] === value);
  if (!Object.hasOwn(symbols, venue) || model?.venue !== venue || model.symbol !== symbols[venue] ||
      model.version !== 'V23-D6' || model.trained_through !== TRAIN_END ||
      !matches(model.horizons, [30, 45, 60]) || !matches(model.features, names) ||
      !Array.isArray(model.cuts) || model.cuts.length !== 3 ||
      !Array.isArray(model.coef) || model.coef.length !== 3 ||
      !model.horizons.every((_, i) => Number.isFinite(model.cuts[i]) && model.cuts[i] > 0 &&
        Array.isArray(model.coef[i]) && model.coef[i].length === names.length &&
        names.every((_, j) => Number.isFinite(model.coef[i][j])))) {
    throw Error('D6 方向模型、交易所、期限或门槛不匹配');
  }
}

export async function loadD6(venue, fetcher = fetch) {
  if (!Object.hasOwn(symbols, venue)) throw Error('不支持的交易所');
  const response = await fetcher(new URL('./d6-' + venue + '.json', import.meta.url), {
    cache: 'no-cache', signal: AbortSignal.timeout(10000)
  });
  if (!response.ok) throw Error('D6 方向权重暂不可用');
  const bytes = await response.arrayBuffer();
  const hash = await crypto.subtle.digest('SHA-256', bytes);
  const hex = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('');
  if (hex !== digests[venue]) throw Error('D6 方向权重校验失败');
  const model = JSON.parse(new TextDecoder().decode(bytes));
  validate(venue, model);
  for (const row of model.coef) Object.freeze(row);
  for (const key of ['coef', 'cuts', 'features', 'horizons']) Object.freeze(model[key]);
  return Object.freeze(model);
}

// Mirror np.rint (ties to even) both at the input scale and at feature rounding.
export function roundEven(x) {
  const floor = Math.floor(x);
  return x - floor === 0.5 && floor % 2 === 0 ? floor : Math.round(x);
}

export function units(value) {
  const n = roundEven(value * 1e6);
  if (!Number.isFinite(value) || n <= 0 || n > Math.floor(Number.MAX_SAFE_INTEGER / DAY)) {
    throw Error('D6 五分钟量价无效或超出计算范围');
  }
  return n;
}

function features(venue, bars) {
  const data = [];
  for (const b of bars) {
    if (!Number.isSafeInteger(b?.t) || b.t <= 0 || b.t % STEP ||
        (data.length && b.t !== data.at(-1).t + STEP) ||
        (b.venue !== undefined && b.venue !== venue) ||
        (b.symbol !== undefined && b.symbol !== symbols[venue]) ||
        b.low > Math.min(b.open, b.close) || b.high < Math.max(b.open, b.close)) {
      throw Error('D6 五分钟行情来源不符、时间不连续或量价异常');
    }
    data.push({t:b.t, open:units(b.open), high:units(b.high), low:units(b.low),
      close:units(b.close), volume:units(b.volume)});
  }
  // 289 closes supply exactly 288 differences. The oldest volume is outside the day.
  const last = data[DAY];
  let distance = 0, volume = 0, high = -Infinity, low = Infinity;
  const aggregates = [];
  for (let n = 1; n <= DAY; n++) {
    const b = data[DAY + 1 - n];
    distance += Math.abs(b.close - data[DAY - n].close);
    volume += b.volume;
    high = Math.max(high, b.high);
    low = Math.min(low, b.low);
    if (windows.includes(n)) aggregates.push({n, distance, volume, high, low});
  }
  const p = distance / DAY, v = volume / DAY;
  const x = [];
  for (const a of aggregates) {
    const d = last.close - data[DAY - a.n].close;
    const z = p ? Math.max(-4, Math.min(4, d / (p * Math.sqrt(a.n)))) : 0;
    const e = a.distance ? d / a.distance : 0;
    const loc = a.high > a.low ? (2 * last.close - a.high - a.low) / (a.high - a.low) : 0;
    const q = Math.min(4, (a.volume / a.n) / v) - 1;
    x.push(z, e, loc, z * Math.abs(e), z * Math.abs(z), z * q);
  }
  x.push(last.high > last.low ? (last.close - last.open) / (last.high - last.low) : 0,
    Math.sign(last.close - data[DAY - 12].close));
  return x.map(value => roundEven(value * 1e8) / 1e8);
}

export function predictD6(venue, bars, exchangeMs, model) {
  validate(venue, model);
  if (!Array.isArray(bars) || bars.length < DAY + 1) throw Error('D6 方向计算需要 289 根已收盘行情');
  const t = bars.at(-1)?.t;
  if (!Number.isSafeInteger(t) || !Number.isSafeInteger(exchangeMs) ||
      t <= TRAIN_END || exchangeMs < t || exchangeMs >= t + STEP) {
    throw Error('D6 行情未闭合、已过期或早于模型适用时间');
  }
  const x = features(venue, bars.slice(-DAY - 1));
  const scores = model.coef.map(row => row.reduce((sum, weight, j) => sum + weight * x[j], 0));
  if (!scores.every(Number.isFinite)) throw Error('D6 方向分数异常');
  return {version:model.version, venue, t, scores, cuts:model.cuts.slice()};
}
