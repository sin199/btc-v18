'use strict';

// The core is pure ECMAScript. Only the command-line wrapper uses Node's file and gzip APIs.
const parents = [
  ['position/locked/votes.csv.gz', 'e2414821f8d9b3b26db5d3b920a4a1bade1e1798e494142e305f5965bccc0347'],
  ['first_move/locked/votes.csv.gz', '864b512035fd0e6b0ed13bb9fe6a20e2d41d58a65bc0f4fb7860fff68c99f3bb'],
  ['position/results/ledger.csv.gz', '04dc2cc07de279ed47fa9abaf296440d9c61357c0f0dec09fc4922aeb6cab661'],
  ['premium/market/waves.csv.gz', '1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d'],
  ['premium/market/quotes.csv.gz', '937ba5a2ed182f7b542f0592abe198b926b14f55b2b8348db360f1f46b36c9bb'],
  ['spot/prints/results/quote.csv.gz', 'bb092dc4b4600a5dba203cab7595f34ea9aeeb9e8c13dcd0144ceb44723f35ef']
];
const simple = ['long', 'short', 'move15', 'reverse15', 'move1', 'reverse1'];
const lags = [180, 360];
const panels = ['H', 'P'];
const windows = ['primary', 'recent'];
const edges = Array.from({length: 7}, (_, i) => Date.UTC(2023, 11 + i*6, 1));
const horizon = 37 * 60000;
const gap = 86400000;

function check(x, msg) {
  if (!x) throw Error(msg);
}

function rows(text, select = null) {
  // All six pinned CSVs contain simple fields. Reject a new quoting convention.
  check(typeof text === 'string' && !text.includes('"'), 'expected simple CSV');
  const [head, ...body] = text.trimEnd().split(/\r?\n/);
  const keys = head.split(',');
  check(new Set(keys).size === keys.length, 'repeated column');
  const indices = (select || keys).map(k => keys.indexOf(k));
  check(!indices.includes(-1), 'missing field in ' + head);
  return body.map(line => {
    const values = line.split(',');
    check(values.length === keys.length, 'column count');
    const row = {};
    for (const j of indices) {
      const v = values[j];
      row[keys[j]] = v === 'True' ? true : v === 'False' ? false :
        v !== '' && Number.isFinite(Number(v)) ? Number(v) : v;
    }
    return row;
  });
}

function csv(data) {
  check(data.length > 0, 'empty output');
  const keys = Object.keys(data[0]);
  const header = keys.join(',');
  const body = data.map(r => {
    check(Object.keys(r).join(',') === header, 'output keys');
    return keys.map(k => {
      const v = r[k];
      check((typeof v === 'number' && Number.isFinite(v)) ||
            (typeof v === 'string' && !/[",\r\n]/.test(v)), 'non-scalar ' + k);
      return String(v);
    }).join(',');
  });
  return [header, ...body, ''].join('\n');
}

function unique(list, fn) {
  const map = new Map(list.map(row => [fn(row), row]));
  check(map.size === list.length, 'duplicate key');
  return map;
}

function group(list, fn) {
  const grouped = new Map();
  for (const row of list) {
    const key = fn(row);
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(row);
  }
  return grouped;
}

const key = (t, lag) => t + '/' + lag;
const total = (list, fn) => list.reduce((s, v) => s + Number(fn(v)), 0);
const pattern = (a, names) => Array.from(names, k => a[k] > 0 ? 'U' : 'D').join('');
const month = t => new Date(t).toISOString().slice(0, 7);
const side = d => d === 1 ? 'long' : d === -1 ? 'short' : 'all';

module.exports = {parents, simple, lags, panels, windows, edges, horizon, gap,
                  rows, csv, check, unique, group, key, total, pattern, month, side};
