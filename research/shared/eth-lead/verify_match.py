"""Independent EL01B controls. Rebuild BTC attributes, then scan all valid prior positions."""
import argparse
import csv
import gzip
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
START = 1638316800000  # 2021-12-01 00:00 UTC
GAP = 1701388800000    # 2023-12-01 00:00 UTC
END = 1796083200000    # 2026-12-01 00:00 UTC
INTERVAL = 900_000
DAYS = 86_400_000
HISTORY = 672


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_bars(folder):
    """Reduce original 5m rows directly. Require every archived 5m timestamp."""
    out = []
    for y in range(2021, 2027):
        for m in range(1, 13):
            if not 202111 <= y * 100 + m <= 202611:
                continue
            label = f'{y}-{m:02}'
            records = []
            for name in ('bt5', 'et5'):
                with np.load(folder / f'{name}-{label}.npz', allow_pickle=False) as f:
                    records.append(f['bars'])
            b, e = records
            check(b.shape == e.shape and b.shape[1] == 7 and np.array_equal(b[:, 0], e[:, 0]),
                  f'Venue timestamp mismatch {label}')
            joint = ((b[:, 5] > 0) & (e[:, 5] > 0)).reshape(-1, 3).all(axis=1)
            oh = np.column_stack([b[::3, 1], b[2::3, 4], b[:, 2].reshape(-1, 3).max(axis=1),
                                  b[:, 3].reshape(-1, 3).min(axis=1)])
            fixed = np.rint(oh * 10**8).astype('int64')
            check(np.all(np.abs(fixed / 10**8 - oh) < 1e-9) and np.all(fixed > 0), label)
            check(np.all(np.diff(b[:, 0]) == INTERVAL // 3), f'5m gap at {label}')
            out.append(np.column_stack((b[2::3, 0].astype('int64') + INTERVAL // 3, fixed, joint)))
    t, op, close, high, low, joint = np.concatenate(out).T
    np.testing.assert_array_equal(t, np.arange(START - 30 * DAYS + INTERVAL, END + 1, INTERVAL))
    return t, op, close - op, high, low, joint


def classify(data, grid):
    t, op, move, high, low, joint = read_bars(data)
    i = np.searchsorted(t, grid['t'])
    np.testing.assert_array_equal(t[i], grid['t'])
    count = np.r_[0, np.cumsum(joint)]
    size = count[i] - count[i - HISTORY]
    good = (joint[i] == 1) & (size >= 660)
    tight = (500 * np.maximum(high[i] - op[i], op[i] - low[i])) < op[i]
    side = -np.sign(move[i])
    np.testing.assert_array_equal(good, grid['ready'])
    np.testing.assert_array_equal(tight, grid['quiet'])
    np.testing.assert_array_equal(-side, grid['btc'])
    # Exact half-open 5 bp bins. E.g. 5.000... bp is assigned to bin 1.
    width = np.abs(move[i]) * 2000 // op[i]
    phase = grid['t'] // (4 * 3600000) % 6
    scale2 = np.square(np.longdouble(10000) * move / op) * joint
    sums = np.r_[np.longdouble(0), np.cumsum(scale2)]
    average = (sums[i] - sums[i - HISTORY]) / size
    bounds = [15**2, 25**2, 40**2]
    band = np.searchsorted(bounds, average, side='right')
    # Re-evaluate close calls with exact rational arithmetic if prefix subtraction is marginal.
    for r in np.flatnonzero(np.min(abs(average[:, None] - bounds), axis=1) <= 1e-6):
        j = int(i[r])
        exact = sum(Fraction(int(move[k]) * 10000, int(op[k])) ** 2
                    for k in range(j - HISTORY, j) if joint[k]) / int(size[r])
        band[r] = sum(exact >= b for b in bounds)
    return good, tight, side, width, phase, band


def independent(data):
    with gzip.open(ROOT / 'locked/grid.csv.gz', 'rt') as f:
        g = np.genfromtxt(f, delimiter=',', names=True, dtype='int64',
                          usecols=('t', 'ready', 'quiet', 'candidate', 'btc', 'raw_alert'))
    last = END - 75 * 60_000
    np.testing.assert_array_equal(g['t'], np.arange(START, last + 1, INTERVAL))
    good, narrow, side, width, phase, band = classify(data, g)
    check(np.all(g['raw_alert'] <= g['candidate']), 'Raw alert without candidate')
    controls = good & narrow & (g['candidate'] == 0) & (side != 0)
    expected = {}
    info = {}
    for name, start, stop in [('early', START, GAP - 75 * 60_000), ('main', GAP + DAYS, last)]:
        inside = (g['t'] >= start) & (g['t'] <= stop)
        active = np.flatnonzero(inside & (g['raw_alert'] == 1))
        free = controls & inside
        totals = Counter()
        for j in active:
            target = int(g['t'][j])
            s = int(side[j])
            other = 0
            if not s:
                totals['flat'] += 1
            else:
                # Inspect the complete 60-day slice. Exclude all controls less than 4 slots old.
                prior = slice(max(0, j - 60 * 96), j - 3)
                previous = np.flatnonzero(free[prior] & (side[prior] == s) &
                                          (width[prior] == width[j]) & (phase[prior] == phase[j]) &
                                          (band[prior] == band[j]))
                if previous.size:
                    k = int(prior.start + previous[-1])
                    other = int(g['t'][k])
                    check(3600000 <= target - other <= 60 * DAYS and start <= other < target, target)
                    # Selected controls need not be chronological. Disable both sides of this one.
                    free[max(0, k - 3):k + 4] = False
                    totals['matched_long' if s == 1 else 'matched_short'] += 1
                else:
                    totals['unmatched'] += 1
            expected[target] = (other, s, name)
        totals['alerts'] = len(active)
        info[name] = dict(totals)
    return expected, info


def run(data, pairs):
    expected, info = independent(data)
    seen = set()
    used = []
    with pairs.open(newline='') as f:
        for line in csv.DictReader(f):
            t = int(line['t'])
            check(t not in seen and t in expected, f'Duplicate or unexpected alert {t}')
            seen.add(t)
            result = int(line['control']), int(line['side']), line['period']
            check(result == expected[t], f'{t} got {result}, expected {expected[t]}')
            if result[0]:
                used.append(result[0])
    check(len(seen) == len(expected), f'Missing alerts {len(expected) - len(seen)}')
    check(np.all(np.diff(sorted(used)) >= 3600000), 'Repeated or overlapping controls')
    return dict(rows=len(seen), matched=len(used), segments=info)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    for arg in ('data', 'pairs', 'out'):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    report = run(args.data, args.pairs)
    with args.out.open('x') as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    print(report)
