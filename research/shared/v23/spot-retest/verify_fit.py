"""Independent LC04 selection check, from fixed market files through the calls table."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


MIN = 60_000
ORIGIN = pd.Timestamp('2021-12-01', tz='UTC').value // 10**6
EDGES = pd.date_range('2023-12-01', periods=13, freq='3MS', tz='UTC')
CUT = np.array([date.value // 10**6 for date in EDGES])
START = (CUT[0] - ORIGIN) // MIN
LENGTH = (CUT[-1] - CUT[0]) // MIN
FIRST = 'index_gap/rank-market/first.npz'
DIGESTS = {
    'perp.npy': '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35',
    'spot.npy': 'a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608',
    FIRST: 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520',
}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def checked(directory, key):
    path = directory / key
    if digest(path) != DIGESTS[key]:
        raise ValueError('Source hash mismatch for ' + key)
    return path


def sweeps(perp, spot):
    # Each view ends at T-1. Row zero covers the 66 minutes preceding the first T.
    def view(data, column):
        values = data[START-66:START+LENGTH-36, column]
        return sliding_window_view(values, 66)[::5]

    highs, lows, closes = [view(perp, col) for col in (1, 2, 3)]
    hi = highs[:, 1:61].max(axis=1)
    lo = lows[:, 1:61].min(axis=1)
    broke_lo = lows[:, -5:].min(axis=1) < lo
    broke_hi = highs[:, -5:].max(axis=1) > hi
    valid = (closes[:, -1] > lo) & (closes[:, -1] < hi)
    for market in (perp, spot):
        valid &= view(market, 4).min(axis=1) > 0
    move = 10_000 * (closes[:, 60] - closes[:, 0])
    limit = 20 * closes[:, 0]
    buy = broke_lo & ~broke_hi & (move <= -limit)
    sell = broke_hi & ~broke_lo & (move >= limit)
    eligible = np.flatnonzero(valid & (buy | sell))
    kept = []
    for row in eligible:
        if not kept or row - kept[-1] >= 12:
            kept.append(row)
    offsets = np.array(kept, dtype=np.int64) * 5
    return offsets, np.where(buy[kept], 1, -1), len(eligible)


def factors(bars, index, sign):
    old = bars[index-65:index-5]
    recent = bars[index-5:index]
    edge = (lambda w: w[:, 2].min()) if sign > 0 else (lambda w: w[:, 1].max())
    e = edge(old)
    initial = bars[index-66, 3]
    p = -10_000 * sign * (old[-1, 3] - initial) / initial
    d = 10_000 * sign * (edge(recent) - e) / e
    r = 10_000 * sign * (recent[-1, 3] - e) / e
    volume = recent[:, 4].sum()
    f = sign * (2 * recent[:, 5].sum() / volume - 1)
    v = np.log(12 * volume / old[:, 4].sum())
    return p, d, r, f, v


def features(perp, spot, times, signs):
    rows = []
    for offset, sign in zip(times, signs):
        p, d, r, f, v = factors(perp, START + offset, sign)
        _, ds, rs, fs, vs = factors(spot, START + offset, sign)
        rows.append((p, d, r, f, v, ds-d, rs-r, fs-f, fs*vs))
    return np.round(rows, 6)


def train_labels(tape, perp, times, signs, use):
    # Only look up endpoints of the two training horizons.
    y = np.full(len(times), np.nan)
    idx = times[use, None] + [2, 5, 32, 35]
    with np.load(tape, allow_pickle=False) as quotes:
        price = quotes['price'][idx].astype(np.int64)
        valid = ((quotes['count'][idx] > 0) & (quotes['delay'][idx] < 10_000)
                 & (quotes['suspect'][idx] == 0) & (price > 0)
                 & (price == perp[START+idx, 0]) & (perp[START+idx, 4] > 0))
    hit = (price[:, 2:] - price[:, :2]) * signs[use, None] > 0
    y[use] = np.where(valid.all(axis=1), hit.mean(axis=1), np.nan)
    return y


def ridge(x, y, test):
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1
    z = (x - mean) / scale
    # Solve ridge as augmented least squares, with the intercept treated separately.
    extra = np.eye(x.shape[1]) * np.sqrt(0.1 * len(y))
    design = np.vstack((z, extra))
    target = np.r_[y - y.mean(), np.zeros(x.shape[1])]
    coef = np.linalg.lstsq(design, target, rcond=None)[0]
    fitted = z @ coef + y.mean()
    predicted = ((test - mean) / scale) @ coef + y.mean()
    return fitted.round(10), predicted.round(10)


def reconstruct(bars, arc):
    perp, spot = [np.load(checked(bars, f), mmap_mode='r', allow_pickle=False)
                  for f in ('perp.npy', 'spot.npy')]
    offsets, sides, n_raw = sweeps(perp, spot)
    values = features(perp, spot, offsets, sides)
    ts = CUT[0] + offsets * MIN
    train = {k: (ts >= CUT[k-4]) & (ts < CUT[k] - 7 * 1440 * MIN)
             for k in range(4, 12)}
    y = train_labels(checked(arc, FIRST), perp, offsets, sides,
                     np.logical_or.reduce(list(train.values())))
    fits, tables = [], []
    for block, window in train.items():
        for side in (1, -1):
            eligible = window & (sides == side)
            tr = eligible & np.isfinite(y)
            te = (ts >= CUT[block]) & (ts < CUT[block+1]) & (sides == side)
            if tr.sum() < 200:
                raise ValueError(f'Insufficient training rows, block {block} side {side}')
            chunk = pd.DataFrame(dict(t=ts[te], block=block, side=side))
            cutoffs = {}
            for model, width in [('A', 9), ('B', 5), ('C', 1)]:
                if model == 'C':
                    fitted, scores = values[tr, 0], values[te, 0]
                else:
                    fitted, scores = ridge(values[tr, :width], y[tr], values[te, :width])
                cutoff = np.sort(fitted)[-144]
                cutoffs[model] = float(cutoff)
                chunk[model.lower()] = scores
                chunk[model] = (scores >= cutoff).astype(int)
            tables.append(chunk)
            fits.append(dict(block=block, side=side, train=int(tr.sum()),
                             missing=int(eligible.sum()-tr.sum()), test=int(te.sum()),
                             thresholds=cutoffs))
    expected = pd.concat(tables).sort_values('t', ignore_index=True)
    report = dict(sources_sha256=DIGESTS, before_cooldown=n_raw,
                  after_cooldown=len(ts), test_rows=len(expected), fits=fits,
                  selected={m: int(expected[m].sum()) for m in 'ABC'})
    return expected, report


def compare(expected, actual):
    if len(actual) != len(expected):
        raise ValueError(f'Expected {len(expected)} calls rows, got {len(actual)}')
    for field in ('t', 'block', 'side', 'A', 'B', 'C'):
        if not np.array_equal(expected[field].to_numpy(), actual[field].to_numpy()):
            raise ValueError('Mismatch in ' + field)
    errors = {}
    for field in 'abc':
        diff = np.abs(expected[field].to_numpy() - actual[field].to_numpy(dtype=float))
        if not np.all(diff <= 1e-8):
            raise ValueError('Score mismatch in ' + field)
        errors[field] = float(diff.max())
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('bars', 'arc', 'calls_csv', 'report_json'):
        parser.add_argument(name, type=Path)
    opts = parser.parse_args()
    expected, report = reconstruct(opts.bars, opts.arc)
    actual = pd.read_csv(opts.calls_csv, float_precision='round_trip')
    report['max_abs_error'] = compare(expected, actual)
    report['calls_sha256'] = digest(opts.calls_csv)
    report['status'] = 'pass'
    with opts.report_json.open('x', encoding='utf-8') as file:
        json.dump(report, file, indent=2, allow_nan=False)
        file.write('\n')


if __name__ == '__main__':
    main()
