"""Causal replay: unobserved and embargoed data may not revise any earlier decisions."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np
import pandas as pd
from spot.source import DAY, TEST, require
from spot.train import compute, load


def run(inputs, frozen, out):
    base, spot, lab, minute, target = load(inputs)
    expected = pd.read_csv(frozen / 'decisions.csv')
    w = json.loads((frozen / 'coefficients.json').read_text())
    a, b = compute(base, spot, lab, minute, target)
    pd.testing.assert_frame_equal(expected, a)
    require(b == w, 'cannot replay locked fit')
    stamps = pd.date_range('2024-12-01', '2026-11-01', freq='MS', tz='UTC')
    report = []
    for m in stamps:
        pivot = m.value // 10**6
        u, c, bars = base.copy(), spot.copy(), minute.copy()
        u.loc[u.t >= pivot, 'G'] *= -1
        u.loc[u.t >= pivot, 'ready'] = 0
        c.loc[c.t >= pivot, 'status'] = 'gone'
        bars.loc[bars.t >= pivot, 's_open'] = 0
        got, coefs = compute(u, c, lab, bars, target)
        require(coefs == w, 'future features changed coefficients')
        earlier = expected.t < pivot
        pd.testing.assert_frame_equal(got.loc[earlier], expected.loc[earlier])
        report.append(dict(utc=m.strftime('%Y-%m'), checked=int(earlier.sum()),
                           later_changed=int((got.loc[~earlier, 'X'] != expected.loc[~earlier, 'X']).sum())))
    # Embargo features must not be part of any fitted labels. They can be causally
    # available for lagged controls or ranking after the cutoff.
    base.loc[base.t.between(TEST-DAY, TEST-1), 'ready'] = 0
    spot.loc[spot.t.between(TEST-DAY, TEST-1), 'status'] = 'gone'
    _, revised = compute(base, spot, lab, minute, target)
    require(revised == w, 'fitted on embargo')
    doc = dict(decisions=sha256((frozen / 'decisions.csv').read_bytes()).hexdigest(),
               embargo_fit_invariant=True, monthly=report)
    with out.open('x') as f:
        json.dump(doc, f, sort_keys=True, indent=2)
        f.write('\n')
    print(len(report), 'cutoffs;', sum(x['checked'] for x in report), 'earlier row comparisons')


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
