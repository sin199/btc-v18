"""Compare only input features, with no labels, outcomes or direction scores."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'supervised'))
from core import END, HISTORY, SYMBOL, archive, features

CHECK = r"""
const assert = require('node:assert/strict');
const {names, windows} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const a = windows[0];
assert.throws(() => features(a.slice(1), names));
assert.throws(() => features(a.concat(a.at(-1)), names));
assert.throws(() => features(a.map(b => ({...b, t:b.t+1})), names));
assert.throws(() => features(a, names.slice(1)));
assert.throws(() => features(a, names.with(1, names[0])));
assert.throws(() => features(a, names.with(1, 'unknown')));
for (const problem of [null, {t:a[1].t}, {t:a[3].t}, {volume:0}, {volume:undefined},
                       {low:0}, {high:-1}, {close:NaN}, {open:Infinity}]) {
  const b = a.slice();
  b[2] = problem ? {...b[2], ...problem} : null;
  assert.throws(() => features(b, names));
}
process.stdout.write(JSON.stringify(windows.map(bars => features(bars,names))));
"""


def test_features():
    rng = np.random.default_rng(2301)
    code = (HERE/'features.js').read_text() + '\n' + CHECK
    for k in SYMBOL:
        b = archive(k, END)
        oracle = features(b)
        # Permuting columns also checks model-defined feature order.
        names = rng.permutation(oracle.columns).tolist()
        indices = [HISTORY, END-1, *rng.choice(np.arange(HISTORY+1, END-1), 128, replace=False)]
        windows = [b.iloc[i-HISTORY:i+1] for i in indices]
        for i, w in zip(indices[:4], windows[:4]):
            np.testing.assert_array_equal(features(w.reset_index(drop=True)).iloc[-1],
                                          oracle.iloc[i])
        flat = windows[0].copy()
        flat[['open', 'high', 'low', 'close', 'volume']] = 1.
        windows.append(flat)
        expected = np.vstack([oracle[names].values[indices], features(flat)[names].values[-1]])
        payload = dict(names=names, windows=[w.to_dict('records') for w in windows])
        output = subprocess.check_output(['node', '-e', code], text=True,
                                         input=json.dumps(payload, allow_nan=False))
        actual = np.asarray(json.loads(output), dtype=float)
        assert expected.shape == actual.shape == (131, 51)
        assert np.isfinite(actual).all()
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1.0001e-6)
        print(k, 'PASS', actual.size, 'values, max absolute difference',
              np.abs(actual-expected).max())


if __name__ == '__main__':
    test_features()
