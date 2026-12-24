// Independent scalar implementation of the 44 signed D2 inputs. Prices are USDT.
function signedFeatures(bars, names) {
  if (bars.length !== 289 || names.length !== 44 || new Set(names).size !== 44) {
    throw Error('模型输入维度不符');
  }
  for (const b of bars) {
    if (![b.vwap, b.index_px, b.mark_px].every(x => Number.isFinite(x) && x > 0) ||
        b.vwap < b.low - .01 || b.vwap > b.high + .01) {
      throw Error('指数、标记或成交均价异常');
    }
  }
  const log = price => Math.log(price) * 1e4;
  const sum = xs => xs.reduce((total, x) => total + x, 0);
  const clip = (x, n) => Math.min(n, Math.max(-n, x));
  const close = bars.map(b => log(b.close));
  const vol = bars.map(b => b.volume);
  const ret = close.slice(1).map((x, i) => x - close[i]);
  const meanVol = n => sum(vol.slice(-n)) / n;
  const f = {};
  for (const n of [1, 3, 6, 12, 36, 72, 288]) {
    const window = bars.slice(-n);
    const path = close[288] - close[288 - n];
    const scale = Math.sqrt(Math.max(n, sum(ret.slice(-n).map(x => x * x))));
    const high = log(Math.max(...window.map(b => b.high)));
    const low = log(Math.min(...window.map(b => b.low)));
    const avg = sum(window.map(b => b.volume * log(b.vwap))) / sum(vol.slice(-n));
    f['move' + n] = clip(path / scale, 4);
    f['eff' + n] = path / Math.max(1, sum(ret.slice(-n).map(Math.abs)));
    f['pos' + n] = (2 * close[288] - high - low) / Math.max(1, high - low);
    f['wap' + n] = clip((close[288] - avg) / scale, 4);
  }
  for (const n of [1, 3, 6, 12]) {
    f['volume_move' + n] = f['move' + n] * clip(Math.log(meanVol(n) / meanVol(288)), 3);
    f['trend_move' + n] = f['move' + n] * Math.abs(f.eff36);
  }
  for (const key of ['index_px', 'mark_px']) {
    const g = bars.slice(1).map((b,i) => close[i+1] - log(b[key]));
    const mu = sum(g) / g.length;
    const sd = Math.max(.1, Math.sqrt(sum(g.map(x => (x - mu) ** 2)) / g.length));
    f[key + '_dist'] = clip((g[287] - mu) / sd, 5);
    for (const n of [1, 3, 12]) f[key + '_change' + n] = clip((g[287] - g[287-n]) / sd, 5);
  }
  return names.map(key => {
    const x = f[key] * 1e6;
    if (!Number.isFinite(x)) throw Error('模型特征缺失');
    const a = Math.floor(x);
    return ((x - a === .5 && a % 2 === 0) ? a : Math.round(x)) / 1e6;
  });
}

function predictBoth(models, bars) {
  const d1 = predict(models.d1, bars);
  const z = signedFeatures(bars, models.d2.features);
  const logits = models.d2.heads.map(head => {
    const x = head.coef.reduce((s, w, i) => s + w * z[i], 0);
    if (!Number.isFinite(x)) throw Error('D2 无法计算');
    return x;
  });
  const scores = logits.map(x => 1 / (1 + Math.exp(-x)));
  const directions = scores.map((p, j) => p === .5 ? d1.directions[j] : p > .5 ? 1 : -1);
  const output = { d1, d2: { scores, directions } };
  if (models.d3) {
    const {moves, projection, scales} = models.d3;
    const a = z[models.d2.features.indexOf('move12')];
    const prior = bars.slice(-25,-12).map(b => Math.log(b.close) * 1e4);
    const squares = prior.slice(1).reduce((s,x,i) => s + (x-prior[i])**2,0);
    const raw = (prior[12]-prior[0])/Math.sqrt(Math.max(12,squares));
    const scaled = Math.min(4,Math.max(-4,raw))*1e6;
    const lo = Math.floor(scaled);
    const b = (scaled-lo===.5 && lo%2===0 ? lo : Math.round(scaled))/1e6;
    const sustained = a*b>0 ? Math.sign(a)*Math.min(Math.abs(a),Math.abs(b)) : 0;
    const residual = logits.map((x,j) => {
      const removed = moves.reduce((u,k,i) => u + z[models.d2.features.indexOf(k)]*projection[i][j],0);
      const score = x-removed+scales[j]*sustained;
      if (!Number.isFinite(score)) throw Error('D3 无法计算');
      return score;
    });
    // Scores for D3 are signed logits, never displayed as calibrated probabilities.
    output.d3 = { scores:residual, directions:residual.map((x,i) =>
      x===0 ? directions[i] : x>0 ? 1 : -1) };
  }
  return output;
}
