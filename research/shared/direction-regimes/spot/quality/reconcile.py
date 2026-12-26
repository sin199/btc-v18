"""Exact BTCUSDT checks. A trade number jump is recorded separately from minute agreement."""
from pathlib import Path
import csv
import json
import sys

import numpy as np
import pandas as pd

from market import download
from spot.source import HERE, TEST, STEP, pinned, require
from spot.build import scale
from spot.train import gate, PRICE
from spot.prints.collect import windows
from spot.prints.fit import summarize, design, MORE
from spot.prints.quote import verify_lock

NAMES = ['open', 'high', 'low', 'close', 'volume', 'taker_buy', 'count']


def minute_reference(cache, times):
    """Pull exactly the two known minute rows per G clock. Keep both open and close times."""
    stamps = (np.asarray(times)[:, None] + np.array([0, STEP])).ravel()
    wanted = pd.DataFrame({'ms': stamps})
    wanted['m'] = pd.to_datetime(stamps, unit='ms', utc=True).strftime('%Y-%m')
    with pinned('sources.csv').open() as f:
        manifest = {r['month']: r for r in csv.DictReader(f) if r['tag'] == 'perp'}
    output = np.full((len(stamps), 9), -1, dtype='int64')
    for m, group in wanted.groupby('m'):
        path, _ = download(cache, 'perp', m, manifest[m])
        frame = pd.read_csv(path, usecols=['open_time', 'close_time', 'open', 'high', 'low', 'close',
                                           'volume', 'taker_buy_volume', 'count'],
                            float_precision='round_trip')
        require(frame.open_time.is_unique and frame.open_time.is_monotonic_increasing, m)
        rows = frame.set_index('open_time', drop=False).reindex(group.ms.values)
        valid = rows.notna().all(axis=1).values
        x = rows.loc[valid]
        output[group.index.values[valid]] = np.c_[x.open_time, x.close_time,
            scale(x[['open', 'high', 'low', 'close']], 100),
            scale(x[['volume', 'taker_buy_volume']], 1000), x['count']].astype('int64')
    return output.reshape(len(times), 2, 9)


def minute(a):
    live = a[a[:, 7] > 0]
    if not len(live):
        return np.zeros(7, dtype='int64')
    return np.array([live[0, 1], live[:, 2].max(), live[:, 3].min(), live[-1, 4],
                     live[:, 5:7].sum(), live[:, 5].sum(), live[:, 7].sum()])


def assess(t, seconds, timestamps, official, asof):
    """Check nominal UTC completion, chronology and exact totals. No model or network access."""
    if asof < t + 2*STEP:
        return 'unfinished'
    if seconds.shape != (120, 14) or not np.array_equal(timestamps, t+np.arange(120)*1000):
        return 'clock'
    if official.shape != (2, 9) or np.any(official < 0):
        return 'missing_minute'
    if not np.issubdtype(seconds.dtype, np.integer) or not np.issubdtype(official.dtype, np.integer):
        return 'numeric'
    if not (np.array_equal(official[:, 0], [t, t+STEP]) and
            np.array_equal(official[:, 1], [t+STEP-1, t+2*STEP-1])):
        return 'bar_time'
    if (seconds < 0).any() or (seconds[:, 8] > seconds[:, 7]).any():
        return 'missing_second'
    for col, live in [(0, seconds[:, 7] > 0), (9, seconds[:, 8] > 0), (11, seconds[:, 7] > seconds[:, 8])]:
        valid = (seconds[:, col] >= timestamps) & (seconds[:, col] < timestamps+1000)
        if not np.array_equal(live, valid) or not np.array_equal(live, seconds[:, col+1] > 0):
            return 'trade_time'
    signed = seconds[:, 5:7] > 0
    if (not np.array_equal(signed[:, 0], seconds[:, 8] > 0) or
            not np.array_equal(signed[:, 1], seconds[:, 7] > seconds[:, 8])):
        return 'trade_size'
    trades = seconds[seconds[:, 7] > 0]
    if np.any(trades[:, 1:5] <= 0) or (trades[:, 2] < trades[:, 1:5].max(1)).any() or (
            trades[:, 3] > trades[:, 1:5].min(1)).any():
        return 'price'
    if not np.any(seconds[:60, 7]) or not np.any(seconds[60:90, 7]):
        return 'empty'
    for offset, i in enumerate([0, 60]):
        diff = minute(seconds[i:i+60]) != official[offset, 2:]
        if diff.any():
            return 'm'+str(offset+1)+'_'+'_'.join(np.array(NAMES)[diff])
    return 'ok'


def compute(t, sec, expected):
    rows = []
    for t0, x, bars in zip(t, sec, expected, strict=True):
        keys = t0 + np.arange(120)*1000
        status = assess(t0, x, keys, bars, t0 + 120000)
        row = dict(t=t0, asof=t0 + 120000, jump90=int(x[:90, 13].sum()), jump120=int(x[:, 13].sum()),
                   status=status)
        for j in range(2):
            reference = bars[j]
            actual = minute(x[j*60:j*60+60])
            row.update({f'm{j+1}_'+k: int(n) for k, n in zip(NAMES, reference[2:])})
            row.update({f'm{j+1}_delta_'+k: int(n) for k, n in zip(NAMES, actual-reference[2:])})
        rows.append(row)
    return pd.DataFrame(rows)


def scores(raw, ready, model):
    revised = raw.assign(usable=np.asarray(ready, int))
    features = design(revised)
    out = revised[['t', 'G', 'usable']].copy()
    for key, cols in [('A', PRICE), ('B', PRICE+MORE)]:
        param = model[key]
        require(cols == param['columns'], 'old variable order')
        w = np.asarray(param['coef'])[:, 1:]
        v = features[cols].to_numpy()
        p = (np.nan_to_num(v)/np.asarray(param['std'])) @ (w[0]-w[1])
        out[key] = np.where(ready, np.rint(p*1.e8), 0).astype('int64')
        out[[key+'_n', key+'_le', key+'_keep']] = gate(raw.t, out[key])
    return out.loc[out.t >= TEST].reset_index(drop=True)


def run(cache, minute_cache, out):
    lock = HERE/'prints/locked'
    verify_lock(lock)
    t, data = windows(cache, HERE/'prints/rollup.csv', 'perp', 120)
    official = minute_reference(minute_cache, t)
    evidence = compute(t, data, official)
    base = pd.read_csv(pinned('tape/locked/inputs.csv'))
    raw = summarize(base, data[:, :90])
    pd.testing.assert_frame_equal(raw, pd.read_csv(lock/'inputs.csv'))
    model = json.loads((lock/'coef.json').read_text())
    old = pd.read_csv(lock/'decisions.csv')
    baseline = scores(raw, raw.usable == 1, model)
    pd.testing.assert_frame_equal(baseline, old[baseline.columns])
    new = scores(raw, evidence.status.eq('ok'), model)
    common = new.usable.eq(1) & old.usable.eq(1)
    require((new.loc[common, ['A','B']] == old.loc[common, ['A','B']]).all().all(),
            'the same inputs must still yield the same score')
    new['before'] = old.usable
    new['transition'] = np.select(
        [common, (old.usable == 0) & (new.usable == 1), (old.usable == 1) & (new.usable == 0)],
        ['both', 'restored', 'dropped'], default='neither')
    out.mkdir()
    evidence.to_csv(out/'evidence.csv', index=False)
    new.to_csv(out/'decisions.csv', index=False)
    print(evidence.status.value_counts().to_dict(), new.transition.value_counts().to_dict(),
          'strong B decisions', int(new.B_keep.sum()))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
