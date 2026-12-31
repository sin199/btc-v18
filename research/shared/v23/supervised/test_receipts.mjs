// Run from supervised/ with node test_receipts.mjs. No browser storage or market data.
import assert from 'node:assert/strict';
import {review} from './live/review.mjs';

const minute = 60000;
const terms = [30, 45, 60];
const origin = Date.UTC(2025, 11, 31, 23);
const g2 = 'V23-G2', g1 = 'V23-G1';
const blank = [null, null, null];

// Represent already validated issues. The displayed side can disagree with D1.
// Replies and withdrawals are kept separate from the issues exposed to review.
function record(offset, delay, shown, moves = blank, opts = {}) {
  const {venue = 'bn', version = g2, whole = false, revoked = []} = opts;
  const bar = origin + offset * minute;
  const seen = bar + delay;
  const signs = shown.map(v => v || 1);
  const calls = terms.map((minutes, i) => ({
    minutes, direction: opts.d1?.[i] ?? signs[i], agreement: true,
    due: seen + minutes * minute, ...(version && {shown: shown[i]}),
  }));
  const guard = version && {
    version, shown, d6: {scores: signs},
    ...(version === g2 && {local: {scores: signs}}),
  };
  const quote = {venue, t: Math.max(bar, seen - (opts.age ?? 4000)), receivedAt: seen, price: 100};
  const issue = {id: venue + '/' + bar, venue, bar, firstVisibleAt: seen, quote,
    version: 'V23-D1', calls, hourSide: 1, ...(guard && {guard})};
  return {issue, moves, whole, revoked};
}

function mock(rows, now) {
  const byId = new Map(rows.map(r => [r.issue.id, r]));
  assert.equal(byId.size, rows.length);
  const issues = venue => rows.map(r => r.issue).filter(g => g.venue === venue)
    .sort((a, b) => a.bar - b.bar);
  return {
    issues,
    start: venue => issues(venue)[0]?.bar ?? null,
    withdrawal: g => byId.get(g.id).whole ? {at: g.firstVisibleAt + 1} : null,
    callWithdrawal: (g, c) => byId.get(g.id).revoked.includes(c.minutes)
      ? {minutes: c.minutes, at: g.firstVisibleAt + 1} : null,
    answer(g, c) {
      const actual = byId.get(g.id).moves[terms.indexOf(c.minutes)];
      if (actual === null || now < c.due) return null;
      return {actual, correct: actual === c.direction};
    },
  };
}

// Reference calculation on the raw fixtures. Select the first issue of each
// half-open hour by deleting its entire window, then partition the survivors.
function reference(rows, venue, horizon, now) {
  const i = terms.indexOf(horizon);
  const all = rows.filter(({issue: g}) => g.venue === venue && g.guard?.version === g2 &&
    g.guard.shown[i] !== 0).sort((a, b) => a.issue.firstVisibleAt - b.issue.firstVisibleAt);
  let remaining = all;
  const spaced = [];
  while (remaining.length) {
    const first = remaining[0];
    spaced.push(first);
    const stop = first.issue.firstVisibleAt + 3600000;
    remaining = remaining.filter(r => r.issue.firstVisibleAt >= stop);
  }
  function counts(batch, side) {
    const selected = batch.filter(r => r.issue.guard.shown[i] === side);
    const due = r => r.issue.firstVisibleAt + horizon * minute;
    const settled = selected.filter(r => r.moves[i] !== null && due(r) <= now);
    const missing = selected.filter(r => r.moves[i] === null && now > due(r) + 15000);
    return {
      issued: selected.length,
      correct: settled.filter(r => r.moves[i] === side).length,
      verified: settled.length,
      pending: selected.length - settled.length - missing.length,
      missing: missing.length,
      withdrawn: selected.filter(r => r.whole || r.revoked.includes(horizon)).length,
      d1: settled.filter(r => r.moves[i] === r.issue.calls[i].direction).length,
    };
  }
  const split = batch => ({long: counts(batch, 1), short: counts(batch, -1)});
  return {all: split(all), spaced: split(spaced)};
}

function compare(rows, venue, now) {
  const ledger = mock(rows, now);
  const {horizons: extra} = review(ledger, venue, now, {bySide:true});
  assert.deepEqual(extra.map(s => s.minutes), terms);
  for (const {minutes, receipts} of extra) {
    assert.deepEqual(receipts, reference(rows, venue, minutes, now));
  }
  return extra.map(s => s.receipts);
}

compare([], 'okx', origin);
const mixed = [
  record(-10, 0, [1, 1, -1], [1, 1, -1], {version: g1}),
  record(-5, 0, [0, 0, 0], [1, 1, -1], {version: null}),
  record(0, 0, [0, 0, 0], [-1, 0, 1]),
  record(5, 59000, [1, 0, -1], [1, -1, 0], {d1: [-1, 1, 1], revoked: [30]}),
  record(10, 0, [-1, 1, 0], [-1, 1, -1], {d1: [1, -1, 1]}),
  // +65 is 1 ms short by first visibility, even though its trade timestamp would pass.
  record(65, 58999, [-1, -1, 1], [-1, -1, 1], {age: 0}),
  record(70, 0, [-1, -1, 1], [-1, -1, 1], {whole: true, revoked: [30], d1: [1, -1, 1]}),
  record(130, 0, [1, -1, -1], [null, null, -1]), // exactly one hour, missing still occupies
  record(135, 0, [-1, 1, 1], [-1, 1, 1]),
  record(190, 1, [-1, 1, -1]), // 1 ms past an hour
  record(5, 59000, [-1, 1, 1], [-1, 1, 1], {venue: 'okx'}),
];
const edge = origin + 220 * minute + 1 + 15000;
const [fast, mid, slow] = compare(mixed, 'bn', edge);
assert.deepEqual(fast.spaced, {
  long: {issued: 2, correct: 1, verified: 1, pending: 0, missing: 1, withdrawn: 1, d1: 0},
  short: {issued: 2, correct: 1, verified: 1, pending: 1, missing: 0, withdrawn: 1, d1: 0},
});
assert.equal(mid.spaced.long.issued, 2); // +10 allowed after +5 abstention
assert.equal(mid.spaced.short.d1, 1);
assert.equal(slow.spaced.short.verified, 2);
assert.equal(slow.spaced.short.correct, 1); // flat is verified and wrong
assert.equal(compare(mixed, 'bn', edge + 1)[0].spaced.short.missing, 1);
assert.equal(compare(mixed, 'okx', edge)[0].spaced.short.correct, 1);

// A reproducible, interleaved set crosses UTC day, month and year boundaries.
let seed = 2304;
function pick(values) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return values[Math.floor(seed / 2**32 * values.length)];
}
const stream = [];
for (let n = 0; n < 480; n++) {
  for (const venue of ['okx', 'bn']) {
    if (pick([true, true, false]) === false) continue;
    const version = pick([g1, null, g2, g2, g2, g2]);
    const shown = terms.map(() => pick([-1, -1, 0, 1, 1]));
    const d1 = version === g2 ? terms.map(() => pick([-1, 1])) : undefined;
    const moves = terms.map(() => pick([null, -1, -1, 0, 1, 1]));
    const revoked = terms.filter((_, i) => version && shown[i] && pick([true, false, false]));
    stream.push(record(5*n, pick([0, 1, 49999, 50000, 89999]), shown, moves, {
      venue, version, d1, revoked, whole: pick([false, false, false, true]),
    }));
  }
}
for (const venue of ['bn', 'okx']) {
  for (const after of [0, 15, 30, 45, 60, 120]) {
    compare(stream, venue, origin + (2400 + after) * minute);
  }
}
console.log('G2 first-visible summaries passed for both venues and all three horizons.');
