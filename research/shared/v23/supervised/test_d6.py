"""Offline parity and input guards for D6. No exchange access or ledger writes."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'd6'))
import train_d6 as d6


JS = r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadD6, predictD6} from './live/d6.mjs';

const {venue, windows} = JSON.parse(readFileSync(0, 'utf8'));
const bytes = readFileSync('../d6/weights/' + venue + '.json');
const model = await loadD6(venue, async (url, options) => {
  assert(url.pathname.endsWith('/live/d6-' + venue + '.json'));
  assert.equal(options.cache, 'no-cache');
  return new Response(bytes);
});
const other = venue === 'okx' ? 'bn' : 'okx';
await assert.rejects(loadD6('unknown', async () => new Response(bytes)), /交易所/);
await assert.rejects(loadD6(other, async () => new Response(bytes)), /校验/);
await assert.rejects(loadD6(venue, async () => new Response(Buffer.concat([bytes, Buffer.from(' ')]))), /校验/);
await assert.rejects(loadD6(venue, async () => new Response('', {status: 404})));
assert.throws(() => { model.coef[0][0] = 0; });

const bars = windows[0], t = bars.at(-1).t, step = 300000;
const run = (b = bars, now = t, m = model) => predictD6(venue, b, now, m);
const first = run();
assert.equal(first.version, 'V23-D6');
assert.equal(first.venue, venue);
assert.equal(first.t, t);
assert.deepEqual(first.cuts, model.cuts);
assert.deepEqual(run(bars, t + step - 1), first);
assert.deepEqual(run(bars.map(b => ({...b, venue, symbol:model.symbol}))), first);
assert.deepEqual(run(Array(1152 - bars.length).fill(null).concat(bars)), first);
for (const now of [t - 1, t + step, t + 0.5, NaN]) assert.throws(() => run(bars, now));
const cutoff = model.trained_through;
const shift = ms => bars.map(b => ({...b, t:b.t - t + ms}));
assert.throws(() => run(shift(cutoff), cutoff));
assert.deepEqual(run(shift(cutoff + step), cutoff + step).scores, first.scores);
assert.throws(() => run(shift(t + 1), t + 1));
assert.throws(() => run(bars.slice(1)));
assert.throws(() => run(bars.with(10, bars[9])));
assert.throws(() => run(bars.with(10, null)));
for (const patch of [{venue:other}, {symbol:'BTCUSD'}, {low:0}, {low:bars[10].open + 1},
    {high:bars[10].close - 1}, {volume:0}, {volume:1e-8}, {volume:1e9}, {volume:'1'},
    {open:NaN}, {close:Infinity}]) {
  assert.throws(() => run(bars.with(10, {...bars[10], ...patch})));
}
for (const patch of [{venue:other}, {version:'V23-D1'}, {symbol:'BTCUSD'}, {trained_through:0},
    {horizons:[30,60,45]}, {features:model.features.toReversed()}, {cuts:[1,0,1]},
    {coef:model.coef.slice(1)}, {coef:model.coef.with(0, model.coef[0].with(0, NaN))}]) {
  assert.throws(() => run(bars, t, {...model, ...patch}));
}
const scores = windows.map(b => run(b, b.at(-1).t + 1000).scores);
assert.deepEqual(scores.at(-4), [0,0,0]);
assert.deepEqual(scores.at(-3), scores.at(-2).map(x => -x));
console.log(JSON.stringify(scores));
"""


def samples(venue, model):
    tape = d6.archive(venue, d6.END)
    # Shift only the offline fixture clock beyond training. D6 has no calendar features.
    tape.t += d6.END * d6.STEP
    indices = np.linspace(d6.HISTORY, len(tape) - 1, 64, dtype=int)
    frames = [tape.iloc[i - d6.HISTORY:i + 1] for i in indices]
    scores = d6.predict(tape, model)[indices].tolist()
    flat = frames[0].copy().reset_index(drop=True)
    flat[['open', 'high', 'low', 'close']] = 50_000.
    flat['volume'] = 1.
    up, down = flat.copy(), flat.copy()
    up.loc[d6.HISTORY, ['high', 'close', 'volume']] = [51_000., 51_000., 1000.]
    down.loc[d6.HISTORY, ['low', 'close', 'volume']] = [49_000., 49_000., 1000.]
    ties = up.copy()
    ties.loc[d6.HISTORY - 1, ['low', 'close', 'volume']] = [49_999., 49_999.9999985, 1.0000025]
    for b in (flat, up, down, ties):
        frames.append(b)
        scores.append(d6.predict(b, model)[-1].tolist())
    return [b.to_dict('records') for b in frames], scores


def test_d6():
    for venue in ('bn', 'okx'):
        model = d6.load(venue)
        windows, expected = samples(venue, model)
        # An isolated JS process loads only this venue's pinned file and the bare bars.
        output = subprocess.check_output(
            ['node', '--input-type=module', '-e', JS], cwd=HERE, text=True,
            input=json.dumps(dict(venue=venue, windows=windows), allow_nan=False))
        np.testing.assert_array_equal(json.loads(output), expected)
        print(venue, len(windows), 'offline windows, all 3 scores identical')


if __name__ == '__main__':
    test_d6()
