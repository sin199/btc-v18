"""Independent LC01 refit. Run python check_fit.py BARS ARC OUT.

Read the locked RF01 candidate list and archived prices. Rebuild the
training labels, all predictors, side-specific thresholds and decisions
without importing the selection or settlement implementations.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier


MINUTE = 60_000
NY = ZoneInfo('America/New_York')
RF = Path(__file__).resolve().parent.parent / 'receipt-flow'
PERP_HASH = '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35'
FIRST_HASH = 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520'
A_HASH = '535da282836d9016095378fd6d6ab4919875a98b6c292d78f10656f106f149e2'


def start(year, months=0):
    dy, m = divmod(11 + months, 12)
    return int(datetime(year + dy, m + 1, 1, tzinfo=timezone.utc).timestamp()) * 1000


BASE = start(2021)
# Work in absolute minute offsets into the perpetual archive.
EDGE = np.array([(start(2023, 3 * k) - BASE) // MINUTE for k in range(13)])


def checked(path, digest):
    with path.open('rb') as f:
        assert hashlib.file_digest(f, 'sha256').hexdigest() == digest, path.name
    return path


def quotes(arc, tape):
    path = checked(arc / 'index_gap/rank-market/first.npz', FIRST_HASH)
    with np.load(path, allow_pickle=False) as data:
        price, delay, trades, flags = (data[k].astype(np.int64)
                                       for k in ('price', 'delay', 'count', 'suspect'))
    assert price.shape == delay.shape == trades.shape == flags.shape == (len(tape),)
    bad = (flags != 0) | (tape[:, 4] <= 0)
    valid = (~bad & (trades > 0) & (price == tape[:, 0])
             & (price > 0) & (delay < 10_000))
    return np.where(valid, price, 0), delay, bad


def targets(tape, first, times):
    """Return +1 or -1 only for a side that succeeds at both lags."""
    price, delay, bad = first
    a = times - EDGE[0]
    assert a.min() >= 0 and a.max() + 35 < len(tape)
    # Both pre-arrival checks reduce to the longer [T,T+5) test. The
    # combined clean-path requirement is [T-1,T+35). At T=0 there is
    # no prior minute in this first-trade archive, so its label is zero.
    previous = tape[np.maximum(a - 1, 0), 3]
    clean = (a > 0) & ~bad[np.maximum(a - 1, 0)]
    for offset in range(35):
        clean &= ~bad[a + offset]
        if offset < 5:
            clean &= tape[a + offset, 1] * 500 < previous * 501
            clean &= tape[a + offset, 2] * 500 > previous * 499

    joint = np.zeros(len(times), dtype=np.int8)
    for lag in (2, 5):
        i = a + lag
        entry, end = price[i], price[i + 30]
        # Scan the two barriers separately. Equal offsets, including
        # two timeouts, produce no identifiable first direction.
        up = np.full(len(times), 30)
        down = np.full(len(times), 30)
        for j in range(30):
            up[(up == 30) & (500 * tape[i + j, 1] >= 501 * entry)] = j
            down[(down == 30) & (500 * tape[i + j, 2] <= 499 * entry)] = j
        side = np.sign(down - up)
        wait = np.minimum(up, down)
        timely = (wait > 5) | ((wait == 5) & (delay[i + 5] >= delay[i]))
        clean &= (entry > 0) & (end > 0) & timely & ((end - entry) * side > 0)
        if lag == 2:
            joint[:] = side
        else:
            clean &= side == joint
    return np.where(clean, joint, 0)


def clock(i):
    local = datetime.fromtimestamp((BASE + int(i) * MINUTE) // 1000, NY)
    return (i % 1440, local.hour * 60 + local.minute,
            local.weekday() < 5, i % 60, i % 480)


def features(perp, times):
    # Explicit right-open slices. Bound working memory for the 240m lookback.
    x = np.empty((len(times), 27))
    for begin in range(0, len(times), 4096):
        i = times[begin:begin + 4096]
        rows = x[begin:begin + len(i)]
        close = perp[i - 1, 3]
        for pos, n in enumerate((5, 15, 60, 240)):
            j = i[:, None] + np.arange(-n, 0)
            high = perp[j, 1].max(axis=1)
            low = perp[j, 2].min(axis=1)
            moves = perp[j, 3] / perp[j - 1, 3] - 1
            volume = perp[j, 4].sum(axis=1)
            buy = perp[j, 5].sum(axis=1)
            k = 5 * pos
            rows[:, k] = (close / perp[i - n - 1, 3] - 1) * 10_000
            rows[:, k + 1] = (high - low) / close * 10_000
            rows[:, k + 2] = np.sqrt(np.sum(moves ** 2, axis=1)) * 10_000
            rows[:, k + 3] = 2 * buy / volume - 1
            rows[:, k + 4] = perp[j, 6].sum(axis=1)
        rows[:, 20] = rows[:, 1] / np.maximum(1, rows[:, 11])
        rows[:, 21] = rows[:, 6] / np.maximum(1, rows[:, 16])
        rows[:, 22:] = [clock(t) for t in i]
    assert np.isfinite(x).all()
    return np.round(x, 6)


def read_candidates():
    path = checked(RF / 'results/candidates.csv', A_HASH)
    a = pd.read_csv(path, usecols=['t', 'side', 'block', 'strength'],
                    float_precision='round_trip')
    assert (np.diff(a.t) >= 60 * MINUTE).all() and (a.t % (5 * MINUTE) == 0).all()
    assert a.side.isin([-1, 1]).all() and np.isfinite(a.strength).all()
    assert (a.strength >= 1).all() and set(a.block) == set(range(12))
    times = (a.t.to_numpy() - BASE) // MINUTE
    assert (times >= EDGE[a.block]).all() and (times < EDGE[a.block + 1] - 60).all()
    return a, times


def predict(train, y, points):
    model = HistGradientBoostingClassifier(
        max_iter=50, learning_rate=.07, max_leaf_nodes=7,
        min_samples_leaf=512, l2_regularization=2, max_bins=63,
        random_state=2303, early_stopping=False)
    model.fit(train, y)
    assert model.n_iter_ == 50 and np.array_equal(model.classes_, [0, 1])
    return model.predict_proba(points)[:, 1]


def verify(out, a, x, grid, train_x, labels):
    cols = ['block', 'side', 'model']
    fit = pd.read_csv(out / 'fit.csv', float_precision='round_trip')
    fit = fit.set_index(cols, verify_integrity=True)
    calls = pd.read_csv(out / 'calls.csv', float_precision='round_trip')
    keys = ['t', 'side', 'block']
    expected = a.loc[a.block >= 4, keys]
    assert len(expected) == len(calls) == 4042 and len(fit) == 48
    assert np.array_equal(expected.values, calls[keys].values)
    calls.index = expected.index
    selected = dict.fromkeys('LVS', 0)
    errors = dict.fromkeys('LVS', 0.)
    threshold_error = 0.
    summary = []
    for block in range(4, 12):
        lo, hi = np.searchsorted(grid, [EDGE[block - 4], EDGE[block - 1] - 60])
        assert lo < hi and grid[hi - 1] + 36 <= EDGE[block - 1]
        for side in (-1, 1):
            cal = np.flatnonzero((a.block == block - 1) & (a.side == side))
            test = np.flatnonzero((a.block == block) & (a.side == side))
            assert len(cal) and len(test)
            both = np.r_[cal, test]
            y = (labels[lo:hi] == side).astype(int)
            summary.append(dict(block=block, side=side, rows=len(y),
                                positives=int(y.sum()), calibration=len(cal)))
            for key, width in [('L', 27), ('V', 22), ('S', 0)]:
                info = fit.loc[(block, side, key)]
                assert info.n_train == (len(y) if width else 0), (block, side, key)
                assert info.positives == (y.sum() if width else 0), (block, side, key)
                assert info.n_cal == len(cal), (block, side, key)
                score = (predict(train_x[lo:hi, :width], y, x[both, :width])
                         if width else a.strength.to_numpy()[both])
                threshold = np.quantile(score[:len(cal)], .85)
                current = score[len(cal):]
                chosen = current >= threshold
                saved = calls.loc[test, 'score_' + key].to_numpy()
                delta = float(np.max(np.abs(current - saved)))
                threshold_error = max(threshold_error, float(abs(threshold - info.threshold)))
                errors[key] = max(errors[key], delta)
                assert threshold == info.threshold, (block, side, key, threshold, info.threshold)
                assert np.array_equal(current, saved), (block, side, key, delta)
                assert np.array_equal(chosen, calls.loc[test, key].to_numpy()), (block, side, key)
                selected[key] += int(chosen.sum())
    return dict(decisions=len(calls), selected=selected, models_refit=32,
                thresholds=len(fit), max_abs_score_error=errors,
                max_abs_threshold_error=threshold_error, folds=summary)


def main(bars, arc, out):
    perp = np.load(checked(bars / 'perp.npy', PERP_HASH), mmap_mode='r', allow_pickle=False)
    assert perp.shape == (EDGE[-1], 7) and perp.dtype == np.int64
    a, t = read_candidates()
    gaps = np.r_[0, np.cumsum(perp[:, 4] <= 0)]
    assert np.all(gaps[t] == gaps[t - 241])
    # Cache common rows only through the end of the last training period.
    grid = np.arange(EDGE[0], EDGE[10] - 60, 5)
    grid = grid[gaps[grid] == gaps[grid - 241]]
    tape = perp[EDGE[0]:]
    labels = targets(tape, quotes(arc, tape), grid)
    need = (a.block >= 3).to_numpy()
    x = features(perp, t[need])
    report = verify(out, a.loc[need].reset_index(drop=True), x, grid,
                    features(perp, grid), labels)
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    main(*map(Path, sys.argv[1:]))
