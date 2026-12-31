"""LC03 independent model audit. Run from lead-response with Python 3.12.

python -B verify_fit.py BARS ARC out MODEL_JSON
No LC03 implementation imports. Rebuild first, compare the saved artifacts last.
"""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import sys

import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist


def utc(year, month):
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp()) * 1000


M = 60_000
WEEK = 7*1440*M
BASE = utc(2021, 12)
BOUND = [utc(y, m) for y in range(2023, 2027) for m in (3, 6, 9, 12)
         if utc(2023, 12) <= utc(y, m) <= utc(2026, 12)]
START, END = BOUND[0], BOUND[-1]
K = 256
OLD = Path('../lead-clock/out/calls.csv')
SIDE = Path('../lead-side/out/calls.csv')
PINS = {
    'perp': '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35',
    'spot': 'a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608',
    'first': 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520',
    'fixed': '6be7089888634a68f25990a7db893751d4779c55bb260c2c60c4fde2eff7480d',
    'side': 'a735302f6889d4d362f4e63f94249f3077bd58492da4d825b574d4e2dbd2ed9c',
}


def check(ok, what):
    if not ok:
        raise ValueError(what)


def pinned(path, key):
    with path.open('rb') as f:
        check(hashlib.file_digest(f, 'sha256').hexdigest() == PINS[key], key)
    return path


def calendar():
    table = pd.read_csv(pinned(OLD, 'fixed'), usecols=['t', 'block', 'V'])
    fixed = table.loc[table.V.eq(1), ['t', 'block']].reset_index(drop=True)
    t = fixed.t.to_numpy()
    check(len(t) == 614 and np.all(np.diff(t) >= 60*M), 'fixed 614')
    check(np.all(t % (5*M) == 0), 'decision clock')
    check((t >= BOUND[4]).all() and (t < END).all(), 'test range')
    check(np.array_equal(np.searchsorted(BOUND, t, side='right')-1, fixed.block),
          'calendar blocks')
    return fixed


def market(folder, name):
    a = np.load(pinned(folder/(name+'.npy'), name), allow_pickle=False, mmap_mode='r')
    check(a.dtype == np.int64 and a.shape == ((END-BASE)//M, 7), 'market grid')
    return a


def features(bars, required):
    """Compute rolling values at minute closes, indexed by the opening clock."""
    # Rolling rows 0,5,...,60 align at the last minute ending at each T.
    left = START-61*M
    data = pd.DataFrame(bars[(left-BASE)//M:],
                        columns=['open', 'high', 'low', 'close', 'volume', 'buy', 'count'],
                        index=pd.RangeIndex(left, END, M))
    last = required-M
    c = data.close.reindex(last).to_numpy()
    prior = []
    for n in (5, 60):
        trailing = data.rolling(window=n, step=5, min_periods=n)
        top = trailing.high.max().reindex(last).to_numpy()
        low = trailing.low.min().reindex(last).to_numpy()
        total = trailing.volume.sum().reindex(last).to_numpy()
        active = trailing.buy.sum().reindex(last).to_numpy()
        before = data.close.reindex(last-n*M).to_numpy()
        with np.errstate(divide='ignore', invalid='ignore'):
            prior.extend([(c/before-1)*10000, (2*c-top-low)/np.maximum(top-low, 1),
                          2*active/total-1])

    # The T-open minute is held separately. No close at or after T+2 is used.
    fresh = data.reindex(required)
    high, low = fresh.high.to_numpy(), fresh.low.to_numpy()
    after, volume = fresh.close.to_numpy(), fresh.volume.to_numpy()
    with np.errstate(divide='ignore', invalid='ignore'):
        extra = [(after/c-1)*10000, (2*after-high-low)/np.maximum(high-low, 1),
                 2*fresh.buy.to_numpy()/volume-1, np.log(volume/(total/60))]
    # At T, include the current bar and its 61 predecessors.
    valid = data.volume.rolling(62, min_periods=62).min().reindex(required).to_numpy() > 0
    trend = np.where(c >= before, 1, -1)
    return np.column_stack(prior), np.column_stack(extra), valid, trend


def targets(perp, arc, grid):
    """Only the union of training clocks receives future labels."""
    path = pinned(arc/'index_gap/rank-market/first.npz', 'first')
    tape = perp[(START-BASE)//M:]
    with np.load(path, allow_pickle=False) as data:
        x = data['price'].astype('int64')
        eligible = ((data['delay'] < 10_000) & (data['count'] > 0)
                    & (data['suspect'] == 0) & (x == tape[:, 0]) & (tape[:, 4] > 0))
    check(len(x) == (END-START)//M, 'first trade grid')
    at = (grid-START)//M
    starts = np.column_stack([at+3, at+6])
    endpoints = np.concatenate([starts, starts+30], axis=1)
    ok = eligible[endpoints].all(axis=1) & (x[endpoints] > 0).all(axis=1)
    return ok, np.sign(x[starts+30]-x[starts])


def rebuild(bars, arc):
    pred = calendar()
    test = pred.t.to_numpy()
    grid = np.arange(START, BOUND[11]-WEEK, 5*M)
    required = np.union1d(grid, test)
    perp, spot = market(bars, 'perp'), market(bars, 'spot')
    b1, y1, p_ok, trend = features(perp, required)
    b2, y2, s_ok, _ = features(spot, required)
    x = np.round(np.column_stack([b1, b2, y1, y2]), 6)
    check(x.shape == (len(required), 20), 'dimensions')
    valid = p_ok & s_ok
    check(np.isfinite(x[valid]).all(), 'feature completeness')
    g = required.searchsorted(grid)
    q = required.searchsorted(test)
    ok, labels = targets(perp, arc, grid)
    trainable = ok & valid[g]
    pred['trend'] = trend[q]
    pred['fallback'] = (~valid[q]).astype(int)
    # No gaps in this signed input set. Fail explicitly if its fallback count changes.
    check(not pred.fallback.any(), 'unexpected missing fixed-time input')
    rows, diagnostics = [], []
    neighbors = {name: np.zeros((len(test), K), dtype=np.int64) for name in ('B', 'Y')}
    filled = np.zeros(len(test), dtype=int)
    ties = dict(B=0, Y=0)
    for b in range(4, 12):
        start, cut = BOUND[b-4], BOUND[b]
        period = trainable & (grid >= start) & (grid < cut-WEEK)
        for d in (-1, 1):
            use = np.flatnonzero(period & (trend[g] == d))
            chosen = np.flatnonzero((pred.block == b) & (pred.trend == d))
            train_t = grid[use]
            check(len(chosen) > 0 and len(train_t) >= K, f'empty fold {b}/{d}')
            check(np.all(np.diff(train_t) > 0), 'ordered train times')
            maturity = int(train_t[-1] + 36*M + 9999)
            check(start <= train_t[0] <= train_t[-1] < cut-WEEK, 'training clocks')
            check(maturity < cut <= test[chosen[0]], 'immature training label')
            filled[chosen] += 1
            rows.append(dict(block=b, trend=d, n=len(use), first=int(train_t[0]),
                             last=int(train_t[-1]), cut=cut))
            train = x[g[use]]
            query = x[q[chosen]]
            scale = np.std(train, axis=0, ddof=0)
            scale[scale == 0] = 1
            for name, width in [('B', 12), ('Y', 20)]:
                # Sort all observations. Stable sorting retains the earlier UTC
                # clock on every tie, including ties at the 256th distance.
                dist = cdist(query[:, :width]/scale[:width],
                             train[:, :width]/scale[:width], metric='sqeuclidean')
                dist = np.round(dist, 8)
                order = np.argsort(dist, axis=1, kind='stable')
                winners = order[:, :K]
                nearest = np.take_along_axis(dist, winners, axis=1)
                check(np.all(np.diff(nearest, axis=1) >= 0), 'distance ordering')
                ties[name] += int(np.sum(nearest[:, -1] == dist[np.arange(len(chosen)), order[:, K]]))
                neighbors[name][chosen] = train_t[winners]
                votes = labels[use[winners]].sum(axis=1)
                pred.loc[chosen, name+'radius'] = nearest[:, -1]
                pred.loc[chosen, [name+'3', name+'6']] = votes
                margin = votes.sum(axis=1)
                pred.loc[chosen, name] = np.where(margin == 0, -d, np.sign(margin))
            diagnostics.append(dict(**rows[-1], n_test=len(chosen),
                                    latest_label_ms=maturity, first_test_ms=int(test[chosen[0]])))
    check(np.all(filled == 1), 'all fixed rows once')
    check(not pred.isna().any().any(), 'missing fitted row')
    for name in ('B', 'Y'):
        for suffix in ('', '3', '6'):
            pred[name+suffix] = pred[name+suffix].astype('int64')
    return pred, pd.DataFrame(rows), neighbors, diagnostics, ties


def controls(pred):
    # Fetch original sides only after fitting and choosing all predictions.
    lc01 = pd.read_csv(pinned(OLD, 'fixed'), usecols=['t', 'block', 'V', 'side', 'fade', 'd1'])
    lc01 = lc01[lc01.V.eq(1)].reset_index(drop=True)
    lc02 = pd.read_csv(pinned(SIDE, 'side'), usecols=['t', 'block', 'X', 'P'])
    for frame in (lc01, lc02):
        check(frame[['t', 'block']].equals(pred[['t', 'block']]), 'historical clocks')
    check((lc01.fade == -pred.trend).all(), 'historical fade')
    pred['X'], pred['G'] = lc02.X, lc01.side
    pred['U'], pred['D'] = 1, -1
    pred['agree'] = ((pred.X == pred.G) & (pred.X == lc02.P)
                     & (pred.X == lc01.d1) & (pred.X == lc01.fade)).astype(int)
    check(pred.agree.sum() == 560, 'historical agreement')
    check(pred[['X', 'G', 'B', 'Y', 'U', 'D']].isin([-1, 1]).all().all(), 'binary calls')


def compare_csv(path, expected, keys):
    actual = pd.read_csv(path, float_precision='round_trip')
    check(len(actual) == len(expected) and set(actual.columns) == set(expected.columns),
          f'{path.name} shape')
    if keys == ['t']:
        check(actual.t.equals(expected.t), 'forecast order')
    actual = actual.sort_values(keys).reset_index(drop=True)
    expected = expected.sort_values(keys).reset_index(drop=True)
    for field in expected.columns:
        a, e = actual[field].to_numpy(), expected[field].to_numpy()
        mismatch = np.flatnonzero(a != e)
        if len(mismatch):
            i = mismatch[0]
            key = tuple(actual[k].iloc[i] for k in keys)
            raise ValueError(f'{path.name} {key} {field} expected {e[i]}, got {a[i]}')


def audit(bars, arc, out):
    calls, folds, neighbors, diagnostics, ties = rebuild(bars, arc)
    controls(calls)
    compare_csv(out/'fit.csv', folds, ['block', 'trend'])
    compare_csv(out/'calls.csv', calls, ['t'])
    models = {}
    with np.load(out/'neighbors.npz', allow_pickle=False) as saved:
        check(sorted(saved.files) == ['B', 'Y'], 'neighbor archive keys')
        for name, ref in neighbors.items():
            values = saved[name]
            check(values.shape == (len(calls), K) and values.dtype == np.dtype('int64'),
                  f'{name} neighbor shape or dtype')
            mismatch = np.argwhere(values != ref)
            if len(mismatch):
                i, j = mismatch[0]
                raise ValueError(f'{name} T={calls.t.iloc[i]} rank={j+1} expected {ref[i,j]}, got {values[i,j]}')
            models[name] = dict(neighbors_checked=int(ref.size),
                                ties_at_cutoff=ties[name],
                                zero_vote_sums=int((calls[name+'3'] + calls[name+'6'] == 0).sum()),
                                long=int(calls[name].eq(1).sum()), short=int(calls[name].eq(-1).sum()))
    return dict(ok=True, calls=len(calls), fit_rows=len(folds), folds=diagnostics, models=models,
                agreement=int(calls.agree.sum()), fallback=int(calls.fallback.sum()),
                votes_checked=4*len(calls), radii_checked=2*len(calls))


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit('Usage: python -B verify_fit.py BARS ARC out MODEL_JSON')
    result = audit(*map(Path, sys.argv[1:4]))
    with Path(sys.argv[4]).open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, sort_keys=True, allow_nan=False)
        f.write('\n')
