// Offline, prefix-only original V15, V17.1 and Radar. No settlement data or scores.
// node legacy.cjs bn|okx [path/to/research] > votes.csv
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {gunzipSync} = require('node:zlib');

const venue = process.argv[2];
assert(['bn', 'okx'].includes(venue), 'Expected bn or okx');
const bn = venue === 'bn';
const research = path.resolve(process.argv[3] || path.join(__dirname, '../../..'));
// v17-okx.json is an exact copy of 24c949d38e00ae6fd6a97fd3a777c15f384f30eb:versions/v17/src/v17-okx.json.
const step = 300000, hour = step * 12, day = 288;
const origin = Date.UTC(2025, 11, 16);
const start = Date.UTC(2026, 11, 17, 0, 5), end = Date.UTC(2026, 11, 31, 11, 25);

function pin(data, digest) {
  assert.equal(createHash('sha256').update(data).digest('hex'), digest);
  return data;
}
function input(name, digest) {
  return pin(fs.readFileSync(path.join(research, name)), digest);
}
// The V21 legacy archive embeds the pinned original functions and Binance weights.
// Only load definitions. Never invoke live feeds, monitor(), inspect() or scan().
const source = input('shared/v21-board/public/legacy.mjs',
  '0e94941b5ed66869680571950cd8ee1a06040d3b9337a97c8c8d25fcfbb40439').toString();
const def = source.slice(source.indexOf('const MODEL='), source.indexOf('const V16='));
const {MODEL, trends, tape14, levels, V17, pullModel} =
  new Function(def + '\nreturn {MODEL,trends,tape14,levels,V17,pullModel}')();
const review = bn ? pullModel : JSON.parse(pin(
  fs.readFileSync(path.join(__dirname, 'v17-okx.json')),
  '879968af73c7d6e89846aa3eb3483179b27596fee7bd6c4da2a8c604d1eba65b'));
assert.equal(review.version, '17.1');
assert.equal(review.venue, venue);
assert(review.trainedThrough < origin + 275 * day * step);

const xs = [], hs = [], hh = new Map(), calls = [], votes = [];
function tick([t, o, h, l, c, v, q, buy, index, mark]) {
  const i = xs.length;
  assert.equal(t, origin + i * step);
  assert([o,h,l,c,v,q,index,mark].every(z => Number.isFinite(z) && z > 0));
  assert(h >= Math.max(o,c) && l <= Math.min(o,c));
  if (bn) assert(Number.isFinite(buy) && buy >= 0 && buy <= v);
  // Same UTC 5-minute slot in the previous twenty complete days.
  let sum = 0;
  if (i >= 20 * day) for (let k = 1; k <= 20; k++) sum += xs[i - k * day].v;
  xs.push({t,o,h,l,c,v,q,index,mark,rvol:sum ? 20 * v / sum : null,ofi:bn ? (2*buy-v)/v : null});
  const at = t + step;
  if (!(at % hour)) {
    const bars = xs.slice(-12);
    hs.push({t:bars[0].t, o:bars[0].o, h:Math.max(...bars.map(x => x.h)),
      l:Math.min(...bars.map(x => x.l)), c});
    if (hs.length >= 150) hh.set(at, trends(hs, 1).get(at));
  }
  if (i < 275 * day - 6) return;
  // tape14 reads the last six raw s/raw values to recover both refractory clocks.
  const r = tape14(xs, hh, i, MODEL)[i];
  assert.equal(r.t, at);
  const v15 = r.call;
  const radar = !v15 && !calls.slice(-6).some(x => x.call) ? r.radar : 0;
  const prev = calls.at(-1);
  let v17 = 0;
  if (prev?.call) {
    const s = prev.call;
    const {limit} = levels(xs[i-1], prev, 0.1, s);
    const f = V17.extract(xs, i-1, s, limit, hh.get(at - at % hour), venue);
    assert.equal(f.at, at);
    if (V17.decide(f, review).pass) v17 = s;
  }
  calls.push(r);
  if (i >= 275 * day) votes.push({t:at, v15, v17, radar});
}

const binary = bn ? input('binance.bin', 'b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f')
  : input('okx.bin', '5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82');
const width = bn ? 10 : 9;
assert.equal(binary.length, 365 * day * width * 8);
for (let i = 0; i < 365 * day; i++) {
  const row = Array.from({length:width}, (_,j) => binary.readDoubleLE(8 * (i * width + j)));
  if (!bn) row.splice(7, 0, null);
  tick(row); // binary timestamps are opens
}
// Compare all 25,908 historical timestamps (including zero votes) by sign.
const audit = gunzipSync(input('codex-b/versions/results/decisions.csv.gz',
  '5986d843769377172fb56bd1194407b1b976035cc4587f5b0dc5c7cf51635c02')).toString().trim().split(/\r?\n/);
const header = audit.shift().split(',');
let n = 0;
for (const line of audit) {
  const row = line.split(',');
  const get = key => row[header.indexOf(key)];
  if (get('venue') !== venue) continue;
  const i = +get('i');
  assert.equal(i, 275 * day + n);
  assert.deepEqual(votes[n++], {t:origin + (i+1)*step, v15:+get('V15'), v17:+get('V17.1'), radar:+get('Radar')});
}
assert.equal(n, 90 * day - 12);
const fresh = gunzipSync(input('shared/v23/d8/flow/inputs/' + venue + '.csv.gz', bn ?
  'dc34ad9dfac6a45aac854294ec487ce710efadba669325c015efbed3b1cff490' :
  'a58de07eed551a3a5255f8642ec55ec467cf68fd357a6156a2951c919aee041d')).toString().trim().split(/\r?\n/);
assert.equal(fresh.shift(), 't,open,high,low,close,volume,quote,buy,index,mark');
for (const line of fresh) {
  const row = line.split(',').map(v => v === '' ? null : Number(v));
  row[0] -= step; // flow CSV timestamps are closes
  tick(row);
  if (row[0] + step === end) break;
}
const rows = votes.filter(x => x.t >= start);
assert.equal(rows.length, (end - start)/step + 1);
assert.equal(rows.at(-1).t, end);
console.error(venue, 'archive matched', n, 'new rows', rows.length);
console.log('t,v15,v17,radar');
for (const {t,v15,v17,radar} of rows) console.log([t,v15,v17,radar].join(','));
