// Mirror supervised/core.py features(b).iloc[-1]. The caller checks venue and finality.
function features(bars, names) {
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
