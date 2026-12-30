// Historical folds only. Build browser feature vectors from a 289-bar slice.
// Independent evaluation of rolling regression and tree weights, with no UI or storage.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {features} from '../supervised/live/model.mjs';
import {inputs} from '../supervised/live/d5.mjs';

const {venue, bars, names, d1, w, cuts, rows, trained} = JSON.parse(readFileSync(0, 'utf8'));
const horizons = [30, 45, 60];
assert.equal(bars.length - 288 - 12, rows.length / 3);
assert.equal(bars[287].t, trained);
assert.equal(w.length, 3);
assert(w.every(a => a.length === 62));
assert.equal(cuts.length, 3);
assert.equal(d1.length, 3);
const stats = {n: 0, maxScoreDiff: 0, d1Diff: 0, d5Diff: 0, strengthDiff: 0};
const dot = (a, b) => a.reduce((y, v, j) => y + v * b[j], 0);
const side = x => x > 0 ? 1 : -1;

function baseline([reg, boost], x) {
  const logit = reg.bias[0] + dot(reg.coef[0], x.map((v, j) => (v-reg.mean[j])/reg.scale[j]));
  let treeSum = boost.bias[0];
  for (const tree of boost.trees[0]) {
    let j = 0;
    for (let k = 0; k < 3; k++) {
      const [f, cut, a, b] = tree[j];
      j = x[f] > cut ? b : a;
    }
    treeSum += tree[j][4];
  }
  assert(Number.isFinite(logit + treeSum));
  // sigmoid(x) + sigmoid(y) > 1 iff x + y > 0.
  return side(logit + treeSum);
}

for (let i = 288; i < bars.length - 12; i++) {
  const b = bars.slice(i - 288, i + 1);
  const x = inputs(venue, b), z = features(b, names);
  const start = b[288].close, trend = Math.sign(start - b[276].close);
  for (let j = 0; j < 3; j++) {
    const h = horizons[j];
    const [time, minutes, old, candidate, score, cut, strong, open, end, label, previous] = rows[stats.n++];
    assert.equal(time, b[288].t);
    assert.equal(minutes, h);
    assert.equal(open, start);
    assert.equal(end, bars[i + h/5].close);
    assert.equal(label, Math.sign(end - start));
    assert.equal(previous, trend);
    assert.equal(cut, cuts[j]);
    const computed = dot(w[j], x);
    assert(Number.isFinite(computed));
    stats.maxScoreDiff = Math.max(stats.maxScoreDiff, Math.abs(computed - score));
    stats.d5Diff += Number(side(computed) !== candidate);
    stats.strengthDiff += Number((Math.abs(computed) >= cut) !== strong);
    stats.d1Diff += Number(baseline(d1[j], z) !== old);
  }
}
assert.equal(stats.n, rows.length);
process.stdout.write(JSON.stringify(stats));
