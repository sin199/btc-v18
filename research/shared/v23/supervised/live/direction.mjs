// V23-D1, identical to ../../forward/weights/lock.json and ../../forward/direction.js.
// Model outputs are directional scores, not estimates of verified accuracy.
import {features} from './model.mjs';

const symbols = {bn: 'BTCUSDT', okx: 'BTC-USDT-SWAP'};
const digests = {
  bn: '23e91fba2b269b47db373ec14e73757c51669e137b197d2f40b974c51f047081',
  okx: '6ababbb5c68a0c43865b265ff75382ff605a5c58efd64b00d980e34f3483cf3f'
};
const STEP = 300000, TRAIN_END = 1797379200000;

function validate(venue, model) {
  if (!Object.hasOwn(symbols, venue) || model?.venue !== venue ||
      model.symbol !== symbols[venue] || model.version !== 'V23-D1' ||
      model.trained_through !== TRAIN_END || model.horizons?.join() !== '30,45,60' ||
      model.families?.join() !== 'logit,boost' || model.heads?.length !== 3 ||
      !model.heads.every(pair => pair.length === 2 &&
        pair.every(h => h.classes?.join() === '0,1' && h.bias?.length === 1) &&
        pair[0].coef?.[0]?.length === 51 && pair[1].trees?.[0]?.length === 80)) {
    throw Error('方向模型、期限或合约不匹配');
  }
}

export async function loadDirection(venue, fetcher = fetch) {
  if (!Object.hasOwn(symbols, venue)) throw Error('不支持的交易所');
  const response = await fetcher(new URL('./d1-' + venue + '.json', import.meta.url), {
    cache: 'no-cache', signal: AbortSignal.timeout(10000)
  });
  if (!response.ok) throw Error('方向权重暂不可用');
  const bytes = await response.arrayBuffer();
  const hash = await crypto.subtle.digest('SHA-256', bytes);
  const hex = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('');
  if (hex !== digests[venue]) throw Error('方向模型权重校验失败');
  const model = JSON.parse(new TextDecoder().decode(bytes));
  validate(venue, model);
  return model;
}

function upScore(head, x) {
  let z = head.bias[0];
  if (head.coef) {
    for (let j = 0; j < x.length; j++) {
      z += head.coef[0][j] * (x[j] - head.mean[j]) / head.scale[j];
    }
  } else {
    for (const tree of head.trees[0]) {
      let index = 0;
      for (let depth = 0; depth < 3; depth++) {
        const [j, cut, left, right] = tree[index];
        index = x[j] <= cut ? left : right;
      }
      z += tree[index][4];
    }
  }
  if (!Number.isFinite(z)) throw Error('方向模型数值异常');
  return 1 / (1 + Math.exp(-z));
}

// exchangeMs checks the latest closed bar. It cannot establish first visibility.
// Registration still requires a fresh post-close trade and a visible foreground view.
export function direction(venue, bars, exchangeMs, model) {
  validate(venue, model);
  if (!Array.isArray(bars) || bars.length < 289) throw Error('方向计算需要 289 根闭合行情');
  const window = bars.slice(-289);
  if (window.some(b => b?.venue !== undefined && b.venue !== venue)) {
    throw Error('方向行情交易所不符');
  }
  const x = features(window, model.features);
  const t = window.at(-1).t;
  if (!Number.isSafeInteger(exchangeMs) || t <= TRAIN_END || exchangeMs < t || exchangeMs >= t + STEP) {
    throw Error('方向行情未闭合、已过期或早于模型适用时间');
  }
  const scores = model.heads.map(pair => pair.map(head => upScore(head, x)));
  return {
    version: model.version, venue, t, valid_before: t + STEP, issue_before: t + 90000,
    horizons: model.horizons.slice(), scores,
    directions: scores.map(([a, b]) => a + b > 1 ? 1 : -1),
    agreement: scores.map(([a, b]) => (a > .5) === (b > .5))
  };
}
