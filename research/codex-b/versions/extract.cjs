// Run only the archived pure feature functions. All times are 5-minute open indexes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [root, venue, directory, mode] = process.argv.slice(2);
const study = version => path.join(root, 'versions', version, 'study');
const {load, fn, src} = require(path.join(study('v17'), 'features.cjs'));
const {V16, input} = require(path.join(study('v16'), 'data.cjs'));
const {xs, hs, hh} = load(venue);
const barMs = 300000, start = 275 * 288, trainingStart = 35 * 288;
const file = name => path.join(directory, venue + '-' + name);
const origin = xs[0].t;
const index = time => (time - origin) / barMs - 1;

function contexts() {
  const four = [];
  for (let i = 0; i < xs.length; i += 48) {
    const bars = xs.slice(i, i + 48);
    four.push({t: bars[0].t, o: bars[0].o, c: bars[47].c,
      h: Math.max(...bars.map(b => b.h)), l: Math.min(...bars.map(b => b.l))});
  }
  const strong = four.map((_, i) => V16.features(four, i, 48 * barMs)?.strong ?? 0);
  for (let i = 210; i < four.length; i += 37) {
    assert.equal(strong[i], V16.features(four.slice(0, i + 1), i, 48 * barMs).strong);
  }
  const live = new Map();
  if (venue === 'bn') {
    V16.run(input, frame => {
      const j = index(frame.t);
      assert.equal(strong[Math.floor((j + 1) / 48) - 1], frame.a.strong);
      live.set(j, frame.live?.s || 0);
    });
  }
  return Array.from({length: xs.length - start}, (_, offset) => {
    const i = start + offset;
    const lastQuarter = i - (i + 1) % 3;
    return [i, strong[Math.floor((i + 1) / 48) - 1], live.get(lastQuarter) ?? null];
  });
}

// Test a truncated tape before, on and after hourly and fold boundaries.
// Check a sample of real calls as well, including the following review bar.
function checkPrefixes(fv14, old) {
  const points = new Set();
  for (let day = 125; day < 365; day += 30) {
    for (const offset of [-2, -1, 0, 10, 11, 12]) points.add(day * 288 + offset);
  }
  let n = 0;
  for (let i = start; i + 1 < xs.length; i++) {
    if (old[i].call && n++ % 25 === 0) points.add(i);
  }
  for (const i of points) {
    const past = xs.slice(0, i + 1);
    const hours = fn.trends(hs.slice(0, Math.floor((i + 1) / 12)), 3);
    const f = fv14(past, i, hours);
    assert.deepEqual(f, fv14(xs, i, hh));
    const call = fn.tape14(past, hours, i, fn.MODEL)[i];
    if (i >= start) assert.deepEqual(call, old[i]);
    const s = call.call || 1;
    const limit = fn.levels(past[i], f, 0.1, s).limit;
    const review = xs.slice(0, i + 2);
    const closed = fn.trends(hs.slice(0, Math.floor((i + 2) / 12)), 1);
    const stamp = Math.floor((review.at(-1).t + barMs) / 3600000) * 3600000;
    assert.deepEqual(fn.V17.extract(review, i, s, limit, closed.get(stamp), venue),
                     fn.V17.extract(xs, i, s, limit, hh.get(stamp), venue));
  }
  console.log(venue + ': checked ' + points.size + ' feature prefixes');
}

function exportSignals() {
  // fv14 is private to the frozen script. Use the same source boundary as features.cjs.
  const original = src('muse-v15.txt');
  const core = original.slice(original.indexOf('const KEY='), original.indexOf('const PATHS='));
  const fv14 = new Function(core + ';return fv14')();
  const width = fv14(xs, trainingStart, hh).plus.length;
  const matrix = new Float64Array((xs.length - trainingStart) * (width + 3));
  for (let i = trainingStart; i < xs.length; i++) {
    const f = fv14(xs, i, hh);
    const offset = (i - trainingStart) * (width + 3);
    matrix.set([f.sigma, +f.up, +f.down], offset);
    matrix.set(f.plus, offset + 3);
  }
  fs.writeFileSync(file('design.bin'), Buffer.from(matrix.buffer));
  const old = fn.tape14(xs, hh, start - 6, fn.MODEL);
  checkPrefixes(fv14, old);
  const signals = contexts().map(([i, strong, trend]) => {
    const r = old[i];
    const watch = !r.call && !old.slice(i - 6, i).some(x => x.call) ? r.radar : 0;
    assert.equal(r.t, xs[i].t + barMs);
    return [i, strong, trend, r.call, watch, r.sigma];
  });
  fs.writeFileSync(file('signals.json'), JSON.stringify(signals));
}

function confirmations() {
  const triggers = JSON.parse(fs.readFileSync(file('seeds.json')));
  const features = triggers.map(([i, s, sigma]) => {
    const limit = fn.levels(xs[i], {sigma}, 0.1, s).limit;
    const close = xs[i + 1].t + barMs;
    const h = hh.get(close - close % 3600000);
    const f = fn.V17.extract(xs, i, s, limit, h, venue);
    assert.equal(f.at, close);
    return {i, limit, vector:f.vector};
  });
  fs.writeFileSync(file('features.json'), JSON.stringify(features));
}

if (mode === 'design') exportSignals();
else if (mode === 'confirm') confirmations();
else throw Error('Expected design or confirm');
