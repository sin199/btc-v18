"""Check V23 live direction against both frozen D1 implementations; no performance claims."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FORWARD = HERE.parent / 'forward'
sys.path.insert(0, str(FORWARD))
import model as d1
import numpy as np
import pandas as pd


JS = r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {direction, loadDirection} from './live/direction.mjs';

const {venue, windows} = JSON.parse(readFileSync(0, 'utf8'));
const bytes = readFileSync('../forward/weights/' + venue + '.json');
const model = await loadDirection(venue, async url => {
  assert(url.pathname.endsWith('/d1-' + venue + '.json'));
  return new Response(bytes);
});
const other = venue === 'okx' ? 'bn' : 'okx';
await assert.rejects(loadDirection(other, async () => new Response(bytes)));
await assert.rejects(loadDirection(venue, async () => new Response(Buffer.concat([bytes, Buffer.from(' ')]))));
await assert.rejects(loadDirection(venue, async () => new Response('', {status: 404})));

const b = windows[0], t = b.at(-1).t;
const compute = (bs=b, at=t, m=model) => direction(venue,bs,at,m);
const first = compute();
assert.equal(first.version,'V23-D1');
assert.equal(first.venue,venue);
assert.equal(first.t,t);
assert.deepEqual(first.horizons,[30,45,60]);
assert.equal(first.issue_before,t+90000);
assert.equal(first.valid_before,t+300000);
assert.deepEqual(compute(b,t+299999), first);
assert.throws(() => compute(b,t-1));
assert.throws(() => compute(b,t+300000));
assert.throws(() => compute(b.slice(1)));
assert.throws(() => compute(b.with(10,b[9])));
assert.throws(() => compute(b.with(10,{...b[10],volume:0})));
assert.throws(() => compute(b.with(10,{...b[10],venue:other})));
assert.throws(() => compute(b,t,{...model,venue:other}));
assert.throws(() => compute(b,t,{...model,horizons:[30,60,45]}));
assert.throws(() => compute(b,t,{...model,version:'V23-early-1'}));
const cutoff = model.trained_through;
assert.throws(() => compute(b.map(bar => ({...bar,t:bar.t-t+cutoff})),cutoff));
const extended = Array.from({length:1152-b.length}, (_,i) =>
   ({...b[0],t:b[0].t-(1152-b.length-i)*300000}));
assert.deepEqual(compute(extended.concat(b)), first);
const answers = windows.map(bars => {
  const row = compute(bars,bars.at(-1).t+20000);
  const frozen = predict(model,bars);
  for (const key of ['directions','agreement','scores']) assert.deepEqual(row[key],frozen[key]);
  return row;
});
console.log(JSON.stringify(answers));
"""


def test_direction():
    js = (FORWARD / 'features.js').read_text() + '\n' + (FORWARD / 'direction.js').read_text() + JS
    for venue in d1.SYMBOL:
        model = d1.load(venue)
        tape = d1.archive(venue, d1.END)
        # Synthetic clock shift by whole weeks exercises the post-training guard
        # without changing the UTC clock features. No synthetic rows are persisted.
        samples = []
        for i in range(0, len(tape)-289, 5000):
            b = tape.iloc[i:i+289].reset_index(drop=True).copy()
            b.t += 53*7*86400000
            samples.append(b)
        for path in sorted((FORWARD/'ledger/issues').glob(venue+'-*.json')):
            issue = json.loads(path.read_text())
            b = pd.DataFrame(issue['bars'])
            assert b.t.iat[-1] == issue['bar']
            assert d1.predict(model,b)['directions'] == issue['directions']
            samples.append(b)
        payload = dict(venue=venue, windows=[b.to_dict('records') for b in samples])
        actual = json.loads(subprocess.check_output(
            ['node','--input-type=module','-e',js],cwd=HERE,text=True,
            input=json.dumps(payload,allow_nan=False)))
        disagreements, error = 0, 0.
        for b, row in zip(samples, actual, strict=True):
            expected = d1.predict(model,b)
            for key in ['directions','agreement']:
                assert row[key] == expected[key]
            diff = np.abs(np.asarray(row['scores'])-np.asarray(expected['scores']))
            assert np.isfinite(diff).all() and diff.max() < 1e-11
            error = max(error,diff.max())
            disagreements += row['agreement'].count(False)
        assert disagreements
        print(venue, len(samples), 'windows,', disagreements,
              'disagreements retained, max score difference', error)


if __name__ == '__main__':
    test_direction()
