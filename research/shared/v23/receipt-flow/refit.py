"""Independent RF01 second-stage replay from A, minute bars and first trades.

Usage: python refit.py BARS ARCHIVE RESULTS
The first-stage candidate list and its C1 strength are inputs to this check.
No fitted parameters, saved features or settlement results are read.
"""
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


MINUTE = 60_000


def december_plus(year, months=0):
    offset, month = divmod(11 + months, 12)
    date = datetime(year + offset, month + 1, 1, tzinfo=timezone.utc)
    return int(date.timestamp()) * 1000


START = december_plus(2021)
EDGES = [december_plus(2023, 3 * i) for i in range(13)]


def records(path):
    with path.open(newline='', encoding='utf-8') as f:
        yield from csv.DictReader(f)


def features(perp, spot, k, side, strength):
    # k opens at T. The last close available at T+1 is close[k].
    def move(bars, left, right):
        return (bars[right - 1, 3] / bars[left - 1, 3] - 1) * 10_000

    closes = perp[k - 61:k, 3]
    minute_bp = (closes[1:] / closes[:-1] - 1) * 10_000
    x = [strength, np.sqrt(np.sum(minute_bp ** 2))]
    for left, right in ((k - 5, k), (k - 60, k), (k, k + 1)):
        x.append(side * move(perp, left, right))
    for left, right in ((k - 5, k), (k, k + 1)):
        for bars in (spot, perp):
            volume, bought = bars[left:right, 4:6].sum(axis=0)
            assert 0 <= bought <= volume and volume > 0
            x.append(side * (2 * bought / volume - 1))
        x.append(side * (move(perp, left, right) - move(spot, left, right)))
    assert np.isfinite(x).all()
    return x


def check_candidates(rows, perp, spot):
    matrix = np.full((len(rows), 11), np.nan)
    last = None
    for i, row in enumerate(rows):
        t, block, side = (int(row[key]) for key in ('t', 'block', 'side'))
        strength = float(row['strength'])
        assert 0 <= block < 12 and EDGES[block] <= t < EDGES[block + 1] - 60 * MINUTE, t
        assert t % (5 * MINUTE) == 0 and side in (-1, 1), t
        assert last is None or t - last >= 60 * MINUTE, t
        last = t
        assert np.isfinite(strength) and strength >= 1, t
        k = (t - START) // MINUTE
        assert np.all(perp[k - 289 * 5:k, 4] > 0), t
        ready = all(np.all(b[k - 60:k + 1, 4] > 0) for b in (spot, perp))
        assert int(row['ready']) == int(ready), t
        if ready:
            matrix[i] = features(perp, spot, k, side, strength)
    return matrix


def labels(times, side, cutoff, first, perp):
    # Even the final search for an exit trade ends before calibration starts.
    assert times.max() + 36 * MINUTE + 10_000 <= cutoff
    stamps = times[:, None] + MINUTE * np.array([3, 33, 6, 36])
    ix = (stamps - EDGES[0]) // MINUTE
    price = first['price'][ix].astype(np.int64)
    valid = ((first['delay'][ix] < 10_000) & (first['count'][ix] > 0)
             & (first['suspect'][ix] == 0) & (price > 0)
             & (price == perp[(stamps - START) // MINUTE, 0]))
    moves = price[:, 1::2] - price[:, ::2]
    return (valid.all(axis=1) & (side * moves > 0).all(axis=1)).astype(int)


def refit(rows, x, first, perp):
    times = np.array([int(r['t']) for r in rows])
    blocks = np.array([int(r['block']) for r in rows])
    sides = np.array([int(r['side']) for r in rows])
    ready = np.isfinite(x[:, 0])
    flags = {key: np.zeros(len(x), dtype=int) for key in 'FPS'}
    scores = {key: np.full(len(x), np.nan) for key in 'FP'}
    for block in range(4, 12):
        for side in (-1, 1):
            usable = ready & (sides == side)
            train = usable & (blocks >= block - 4) & (blocks <= block - 2)
            calib = usable & (blocks == block - 1)
            test = usable & (blocks == block)
            assert train.any() and calib.any()
            assert times[calib].max() + MINUTE <= EDGES[block]
            y = labels(times[train], side, EDGES[block - 1], first, perp)
            if not test.any():
                continue
            flags['S'][test] = x[test, 0] >= np.quantile(x[calib, 0], .70)
            for key, width in [('P', 5), ('F', 11)]:
                scale = StandardScaler().fit(x[train, :width])
                model = LogisticRegression(C=.1, solver='lbfgs', max_iter=1000, tol=1e-10)
                model.fit(scale.transform(x[train, :width]), y)
                assert model.n_iter_.max() < model.max_iter
                prev = model.decision_function(scale.transform(x[calib, :width]))
                cur = model.decision_function(scale.transform(x[test, :width]))
                scores[key][test] = cur
                flags[key][test] = cur >= np.quantile(prev, .70)
    return flags, scores


def compare(rows, decisions, flags, scores):
    idx = [i for i, row in enumerate(rows) if int(row['block']) >= 4]
    assert len(idx) == len(decisions)
    errors = dict(F=0., P=0.)
    for i, decision in zip(idx, decisions):
        t = int(rows[i]['t'])
        assert int(decision['t']) == t and int(decision['side']) == int(rows[i]['side']), t
        for key in flags:
            assert int(decision[key]) == flags[key][i], (t, key)
        for key in scores:
            saved = decision['score_' + key]
            if not int(rows[i]['ready']):
                assert saved == '' and np.isnan(scores[key][i]), (t, key)
                continue
            error = abs(float(saved) - float(scores[key][i]))
            assert error <= 1e-6, (t, key, error)
            errors[key] = max(errors[key], error)
    return dict(candidates=len(rows), decisions=len(idx), test_blocks=8,
                ready_decisions=sum(int(rows[i]['ready']) for i in idx),
                selected={key: int(a.sum()) for key, a in flags.items()},
                max_abs_score_error=errors)


def main(bars, archive, results):
    perp, spot = (np.load(bars / name, mmap_mode='r') for name in ('perp.npy', 'spot.npy'))
    assert perp.shape == spot.shape == ((EDGES[-1] - START) // MINUTE, 7)
    with np.load(archive / 'index_gap' / 'rank-market' / 'first.npz') as data:
        first = {key: data[key] for key in ('price', 'count', 'suspect', 'delay')}
    assert all(a.shape == ((EDGES[-1] - EDGES[0]) // MINUTE,) for a in first.values())
    rows = list(records(results / 'candidates.csv'))
    matrix = check_candidates(rows, perp, spot)
    flags, scores = refit(rows, matrix, first, perp)
    decisions = list(records(results / 'decisions.csv'))
    print(json.dumps(compare(rows, decisions, flags, scores), sort_keys=True))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    main(*map(Path, sys.argv[1:]))
