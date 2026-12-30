// Two offline OKX comparisons. All inputs are local. Never import the app or issue a call.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, readdirSync} from 'node:fs';
import {isAbsolute, join} from 'node:path';
import {direction, loadDirection} from '../supervised/live/direction.mjs';
import {loadD6, predictD6} from '../supervised/live/d6.mjs';
import {contextFor, guardFor} from '../supervised/live/guard.mjs';

const g2 = process.argv[2] === '--g2';
const args = process.argv.slice(g2 ? 3 : 2);
const [stream, comparison] = args;
assert(stream && isAbsolute(stream) && args.length <= 2,
  'node diagnose.mjs [--g2] /absolute/path/to/d5/stream [comparison.csv]');
const venue = 'okx', step = 300000, horizons = [30, 45, 60];
const cols = ['t', 'open', 'high', 'low', 'close', 'volume'];
const read = name => readFileSync(new URL(name, import.meta.url));
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const local = path => async () => new Response(read(path));
const d1Model = await loadDirection(venue, local('../forward/weights/okx.json'));
const d6Model = await loadD6(venue, local('weights/okx.json'));
// The G1 reproduction does not depend on L1 or G2.
const extra = g2 ? await import('../supervised/live/local.mjs') : null;
const guardLocal = g2 ? (await import('../supervised/live/guard.mjs')).guardLocal : null;
const l1Model = g2 ? await extra.loadLocal(venue, local('local_weights/okx.json')) : null;

function toBar(row) {
  assert.equal(row.length, cols.length);
  assert(row.every(Number.isFinite));
  const [t, open, high, low, close, volume] = row;
  assert(low > 0 && high >= Math.max(open, close) && low <= Math.min(open, close) && volume > 0);
  return {t, open, high, low, close, volume};
}

function simulate(bars, now, directions, quote) {
  const context = contextFor(bars);
  const d6 = predictD6(venue, bars, now, d6Model);
  const prediction = {venue, t:context.t, context, directions, d6};
  const guard = guardFor(prediction, {...quote,venue});
  const local = g2 ? extra.predictLocal(venue, bars, now, l1Model) : null;
  const next = g2 ? guardLocal({...prediction,local}, {...quote,venue}) : null;
  return horizons.map((h,i) => ({
    h, t:context.t, d1:directions[i], d6:Math.sign(d6.scores[i]),
    g1:guard.shown[i], reason:guard.reasons[i], prior:Math.sign(context.hour),
    ...(g2 ? {l1:Math.sign(local.scores[i]),g2:next.shown[i]} : {})
  }));
}

// The current window is a close-to-close proxy. No simulated visibility or trade timestamps.
const tapeBytes = read('inputs/okx.csv');
assert.equal(hash(tapeBytes), '63c8d9a5e4e05ca2dc416ea654b3a84baa080cd55fdc2bf34b783152beb71580');
const [header,...lines] = tapeBytes.toString().trim().split(/\r?\n/);
assert.equal(header, cols.join(','));
assert.equal(lines.length, 361);
const tape = lines.map((s,i) => {
  const b = toBar(s.split(',').map(Number));
  assert.equal(b.t, Date.parse('2026-12-30T08:30Z') + (i - 288) * step);
  return b;
});
const recent = [];
for (let i = 288; i + 12 < tape.length; i++) {
  const bars = tape.slice(i - 288, i + 1);
  const {t,close} = tape[i];
  const old = direction(venue, bars, t, d1Model);
  const votes = simulate(bars, t, old.directions, {t, price:close});
  for (const v of votes) {
    recent.push({...v, slot:i - 287, actual:Math.sign(tape[i + v.h/5].close - close)});
  }
}

// Pin the complete D5 research stream, including the final receipts and all outcomes.
const commit = '240395722f0f7d044f1c27d5222952850942464a';
const files = new Map();
for (const dir of ['acks','answers','batches','issues']) {
  for (const file of readdirSync(join(stream,dir)).sort()) {
    const key = dir + '/' + file;
    files.set(key, readFileSync(join(stream,key)));
  }
}
const streamSha = hash([...files].map(([key,b]) => hash(b) + '  ' + key + '\n').join(''));
assert.equal(files.size, 1056);
assert.equal(streamSha, '23ca259fd7d1b235e6479de9a6b8ada08fd94a9a8db86405479c819f0b9f5fb4');
const get = key => JSON.parse(files.get(key));
const historical = [], earliest = new Map(), ticks = new Map();
function checkTick(id, t, price) {
  assert(Number.isSafeInteger(id) && id > 0 && Number.isSafeInteger(t) && t > 0 &&
    Number.isFinite(price) && price > 0);
  if (ticks.has(id)) assert.deepEqual(ticks.get(id), [t,price]);
  ticks.set(id,[t,price]);
}
let previousAck;
for (let batch = 1; batch <= 48; batch++) {
  const file = String(batch).padStart(3,'0') + '.json';
  const manifest = get('batches/' + file), ack = get('acks/' + file);
  assert(manifest.batch === batch && ack.batch === batch && manifest.forecasts.length === 5 && ack.count === 5);
  if (previousAck) assert.deepEqual(manifest.previous, previousAck);
  previousAck = ack;
  for (const [i, claim] of manifest.forecasts.entries()) {
    const slot = (batch-1)*5 + i + 1;
    const bar = Date.parse('2026-12-29T11:30Z') + (slot-1)*step;
    const name = 'okx-' + bar, path = 'issues/' + name + '.json';
    const issue = get(path), q = issue.quote, start = issue.price, issued = issue.issued;
    const digest = hash(files.get(path));
    assert.equal(claim.sha256,digest);
    assert(issue.lock === manifest.lock && issue.venue === venue && issue.symbol === 'BTC-USDT-SWAP');
    assert(issue.bar === bar && claim.bar === bar && claim.price === start && claim.issued === issued);
    assert.deepEqual(issue.version, ['V23-D1','V23-D5']);
    assert.deepEqual(issue.columns,cols);
    assert.deepEqual(issue.d1.directions,claim.d1);
    assert.equal(issue.bars.length,289);
    assert(bar <= issue.source.received && issue.source.received <= issue.requested &&
      issue.requested <= q.received && q.received <= issued && issued < bar + 90000);
    checkTick(q.trade_id,q.t,q.price);
    assert(start === q.price && q.t >= bar && q.t <= q.received && issued - q.t <= 5000);
    const firstDue = issued + 1800000;
    assert(issued <= ack.git_ms + 999 &&
      Math.max(ack.git_ms + 999, ack.http_date_ms + 999, ack.activity_ms + 999, ack.confirmed_ms) < firstDue);
    const bars = issue.bars.map(toBar);
    assert.equal(bars.at(-1).t,bar);
    // Deliberately consume the recorded D1 only. D6 and G1 did not exist at issuance.
    const votes = simulate(bars, issued, issue.d1.directions, q);
    for (const v of votes) {
      const answer = get('answers/' + name + '-' + v.h + '.json');
      const end = answer.trade, due = issued + v.h * 60000;
      assert(answer.sha256 === digest && answer.due === due && answer.horizon === v.h);
      checkTick(end.previous_trade_id,end.previous_t,end.previous_price);
      checkTick(end.trade_id,end.t,end.price);
      assert(q.trade_id < end.trade_id && end.previous_trade_id + 1 === end.trade_id);
      assert(end.previous_t < due && due <= end.t && end.t <= due + 15000 &&
        end.t <= end.received && end.received <= end.cross_received);
      const separate = q.t >= (earliest.get(v.h) || 0);
      if (separate) earliest.set(v.h, due + 15000);
      historical.push({...v,slot,issued,start,quote_t:q.t,trade_id:q.trade_id,due,
        end:end.price,end_t:end.t,end_id:end.trade_id,actual:Math.sign(end.price-start),separate});
    }
  }
}

// The published stream alone suffices. If a recomputed D5 table is present, require parity.
if (comparison) {
  const [line,...body] = readFileSync(comparison,'utf8').trim().split(/\r?\n/);
  const keys = line.split(',');
  const records = new Map(historical.map(r => [r.slot + '/' + r.h, r]));
  for (const s of body) {
    const values = s.split(',');
    assert.equal(values.length,keys.length);
    const ref = Object.fromEntries(keys.map((key,i) => [key, values[i]]));
    const key = ref.slot + '/' + ref.h, row = records.get(key);
    assert(row && ref.status === 'verified' && ref.early === 'True');
    for (const k of ['t','issued','start','quote_t','trade_id','due','d1','end','end_t','end_id','actual']) {
      assert.equal(Number(ref[k]),row[k],key + ' ' + k);
    }
    assert.equal(Number(ref.trend),row.prior);
    assert.equal(ref.separate, row.separate ? 'True' : 'False');
    assert.equal(ref.d1_hit, row.d1 === row.actual ? 'True' : 'False');
    records.delete(key);
  }
  assert.equal(records.size,0);
}

function count(rows) {
  const n = rows.length;
  const howMany = f => rows.filter(f).length;
  const out = {n, first_t:rows[0].t, last_t:rows.at(-1).t,
    actual_up:howMany(r=>r.actual>0), actual_down:howMany(r=>r.actual<0), flat:howMany(r=>!r.actual),
    trend:howMany(r=>r.prior*r.actual>0), fade:howMany(r=>r.prior*r.actual<0)};
  for (const name of ['d1','d6','g1']) {
    let run = 0, longest = 0;
    for (const r of rows) {
      run = r[name] < 0 ? run+1 : 0;
      longest = Math.max(longest,run);
    }
    const calls = howMany(r=>r[name]!==0), down = howMany(r=>r[name]<0);
    const stats = {calls, down, down_rate:calls ? down/calls : null, down_run:longest,
      hits:howMany(r=>r[name]*r.actual>0), up_hits:howMany(r=>r[name]>0 && r.actual>0),
      down_hits:howMany(r=>r[name]<0 && r.actual<0)};
    for (const [k,v] of Object.entries(stats)) out[name+'_'+k] = v;
  }
  Object.assign(out,{
    g1_up_base:howMany(r=>r.g1 && r.actual>0), g1_down_base:howMany(r=>r.g1 && r.actual<0),
    g1_flat:howMany(r=>r.g1 && !r.actual), g1_trend:howMany(r=>r.g1 && r.prior*r.actual>0),
    g1_fade:howMany(r=>r.g1 && r.prior*r.actual<0), abstain:n-out.g1_calls,
    blocked_wrong:howMany(r=>!r.g1 && r.d1*r.actual<=0),
    blocked_right:howMany(r=>!r.g1 && r.d1*r.actual>0),
    reasons:Object.fromEntries(['split','quote','trend'].map(k=>[k,howMany(r=>r.reason===k)]))
  });
  assert(out.g1_hits + out.blocked_right === out.d1_hits &&
    out.blocked_right + out.blocked_wrong === out.abstain &&
    out.abstain === Object.values(out.reasons).reduce((a,b)=>a+b,0));
  return out;
}

function compare(rows, minutes = horizons) {
  return minutes.map(h => {
    const all = rows.filter(r=>r.h===h);
    const stride = h/5;
    const result = {minutes:h, all:count(all), stride,
      sparse:count(all.filter(r=>(r.slot-1)%stride===0))};
    if (all[0].separate !== undefined) result.separate = count(all.filter(r=>r.separate));
    return result;
  });
}
const hour = historical.filter(r=>r.h===60);
const run = hour.slice(114,163);
assert(hour[113].d1===1 && hour[163].d1===1 && run.every(r=>r.d1===-1));
const output = {
  venue, symbol:'BTC-USDT-SWAP', binance:'HTTP 451', mode:'offline diagnostic only',
  close_to_close:{input_sha256:hash(tapeBytes), rows:tape.length, final_t:tape.at(-1).t,
    periods:compare(recent)},
  research:{commit, stream_sha256:streamSha, issued:240, outcomes:historical.length,
    distinct_end_ids:new Set(historical.map(r=>r.end_id)).size,
    max_delay_ms:Math.max(...historical.map(r=>r.end_t-r.due)),
    periods:compare(historical), last_120:compare(historical.filter(r=>r.slot>=121)),
    slots_115_163:{first_issued:run[0].issued, first_price:run[0].start,
      last_issued:run.at(-1).issued, last_price:run.at(-1).start, last_end:run.at(-1).end,
      ...compare(run,[60])[0]}}
};
// G2 exposes checked rows to check_g2.py via stdout, without touching the G1 output file.
process.stdout.write((g2 ? JSON.stringify({recent,historical}) : JSON.stringify(output,null,2)) + '\n');
