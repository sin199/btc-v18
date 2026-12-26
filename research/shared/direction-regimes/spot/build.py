"""Stream checked Binance spot archives, select only visible bars, and build pre-gap labels."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import csv
import sys
import numpy as np
import pandas as pd

from market import download, unpack
from spot.source import (BASE, BEGIN, DAY, END, GAP, STEP, TEST, by_day, filename,
                         pinned, require, stamps)

SPOT = ['open1', 'high60', 'low60', 'last60', 'last90', 'buy60', 'sell60',
        'buy30', 'sell30', 'traded60', 'traded30', 'age60', 'age90']
FLAT = ['open', 'high', 'low', 'close', 'buy', 'sell']


def scale(x, k):
    y = np.asarray(x) * k
    require(np.isfinite(y).all() and np.all(np.abs(y - np.rint(y)) < .01), 'unexpected precision')
    return np.rint(y).astype('int64')


def minute_sources(cache, tags, first='2023-12', last='2026-11'):
    """Verify original ZIP bytes, plus the normalized array, if already cached."""
    months = pd.period_range(first, last, freq='M').astype(str)
    with pinned('sources.csv').open() as f:
        index = {(r['tag'], r['month']): r for r in csv.DictReader(f)}
    cache.mkdir(parents=True, exist_ok=True)
    for m in months:
        result = {}
        for tag in tags:
            row = index[tag, m]
            path, _ = download(cache, tag, m, row)
            if path.with_suffix('.npy').is_file():
                a = np.load(path.with_suffix('.npy'), allow_pickle=False)
            else:
                a, _ = unpack(path, tag, m)
            require(sha256(a.tobytes()).hexdigest() == row['normalized'], path.name)
            result[tag] = a
        yield m, result


def first_minute(a, t):
    i = np.searchsorted(a[:, 0], t)
    require(np.array_equal(a[i, 0], t), 'minute alignment')
    rows = a[i]
    good = np.isfinite(rows).all(axis=1) & (rows[:, 5] > 0)
    price = scale(np.where(good[:, None], rows[:, 1:5], 0.), 100)
    size = scale(np.where(good[:, None], rows[:, [5, 7]], 0.), 10**8)
    return np.column_stack([price, size[:, 1], size[:, 0] - size[:, 1]])


def visible(minutes, times):
    """Exact T minute only. No second-minute open or high/low is exposed to predictors."""
    return np.hstack([first_minute(minutes[k], times) for k in ('perp', 'spot')])


def broad(clock, cache):
    tr = clock.loc[(clock.t >= BEGIN) & (clock.t + 36*STEP <= GAP)
                   & (clock.common == 1) & (clock.G != 0), ['t', 'G', 'G_act']].copy()
    require(len(tr) == 7563 and (tr.G_act == 1).sum() == 312, 'G training clock')
    test = clock.loc[(clock.t >= TEST) & (clock.t < END) & (clock.G_act == 1),
                     ['t', 'G', 'G_act']].copy()
    require(len(test) == 665, 'G test clock')
    all_rows = pd.concat([tr, test], ignore_index=True)
    months = pd.to_datetime(all_rows.t, unit='ms', utc=True).dt.strftime('%Y-%m')
    features, labels = [], []
    for m, bars in minute_sources(cache, ('perp', 'spot')):
        sl = all_rows.loc[months == m].copy()
        t = sl.t.to_numpy()
        data = visible(bars, t)
        sl[[k + name for k in ('u_', 's_') for name in FLAT]] = data
        features.append(sl)
        # Eligibility determined by T, never by later prices. Open questions with
        # crossing months are resolved only from the training archive below.
        if m < '2024-12':
            a = bars['perp']
            labels.append(a[a[:, 0] < GAP][:, [0, 1, 5]])
    frame = pd.concat(features, ignore_index=True)
    require(all_rows.equals(frame[list(all_rows.columns)]), 'rows lost')
    a = np.concatenate(labels)
    lab = tr[['t']].reset_index(drop=True)
    for d in [2, 5, 32, 35]:
        ts = lab.t.to_numpy() + d * STEP
        i = np.searchsorted(a[:, 0], ts)
        require(np.array_equal(a[i, 0], ts) and (ts + STEP <= GAP).all(), 'target leakage')
        lab[f'p{d}'] = scale(np.where(a[i, 2] > 0, a[i, 1], 0.), 100)
    return frame, lab


def aggregate(t, a, mult):
    default = dict(t=t, **dict.fromkeys(SPOT, 0))
    if len(a) != 90 or not np.array_equal(a[:, 0], (t + 1000 * np.arange(90)) * mult):
        return dict(default, status='grid')
    if not np.all(a[:, 6] == a[:, 0] + 1000*mult - 1):
        return dict(default, status='partial')
    require(np.isfinite(a).all() and np.all((a[:, 9] >= 0) & (a[:, 9] <= a[:, 5])), t)
    require(((a[:, 8] > 0) == (a[:, 5] > 0)).all(), ('trade count', t))
    op, hi, lo, close = scale(a[:, 1:5], 100).T
    vol, buy = scale(a[:, [5, 9]], 10**8).T
    sell = vol - buy
    n = np.flatnonzero(vol[:60] > 0)
    j = np.flatnonzero(vol[60:] > 0) + 60
    if not len(n) or not len(j):
        return dict(default, status='no_trades')
    require((lo <= np.minimum(op, close)).all() and (np.maximum(op, close) <= hi).all(), t)
    return dict(t=t, open1=op[n[0]], high60=hi[n].max(), low60=lo[n].min(),
                last60=close[n[-1]], last90=close[j[-1]], buy60=buy[:60].sum(),
                sell60=sell[:60].sum(), buy30=buy[60:].sum(), sell30=sell[60:].sum(),
                traded60=len(n), traded30=len(j), age60=59-n[-1], age90=89-j[-1], status='ok')


def daily(cache, row, times):
    name = filename(row['day'])
    require(row['url'] == BASE + name, name)
    if row['status'] != 'ok':
        return [dict(t=t, **dict.fromkeys(SPOT, 0), status=row['status']) for t in times]
    blob = (cache / name).read_bytes()
    require(sha256(blob).hexdigest() == row['sha256'] and len(blob) == int(row['size']), name)
    with ZipFile(BytesIO(blob)) as z:
        member = name[:-3] + 'csv'
        require(z.namelist() == [member], name)
        raw = z.read(member)
    # Do not use future bars even for a missing-data screen. Decode the time key
    # first, and materialize only the union of the registered 90-second windows.
    mult = 1000 if row['day'] >= '2025-01-01' else 1
    lines = raw.splitlines()
    if lines and lines[0].startswith(b'open_time,'):
        lines = lines[1:]
    key = np.fromiter((int(r.partition(b',')[0]) for r in lines), 'int64', count=len(lines))
    require(np.all(np.diff(key) > 0) and (key // (DAY * mult) == times[0] // DAY).all(), name)
    boxes = []
    for t in times:
        i, k = np.searchsorted(key, [t * mult, (t + 90000) * mult])
        if i == k:
            block = np.zeros((0, 10))
        else:
            block = pd.read_csv(BytesIO(b'\n'.join(lines[i:k])), header=None,
                                float_precision='round_trip').to_numpy()
        boxes.append(aggregate(t, block, mult))
    return boxes


def run(cache, folder, manifest, output):
    with manifest.open() as f:
        rows = list(csv.DictReader(f))
    days = by_day()
    require([r['day'] for r in rows] == list(days), 'source day order')
    spot = []
    with ThreadPoolExecutor(3) as pool:
        for batch in pool.map(lambda r: daily(folder, r, days[r['day']]), rows):
            spot.extend(batch)
    sec = pd.DataFrame(spot)
    require(sec.t.tolist() == stamps(), 'spot timestamps changed')
    main = pd.read_csv(pinned('locked/calls.csv.gz'))
    alerts = main.loc[(main.t >= BEGIN) & (main.G_act == 1), ['t', 'G']].reset_index(drop=True)
    fixed = pd.read_csv(pinned('tape/locked/inputs.csv'))
    require(alerts.equals(fixed[['t', 'G']]), 'G clock or score changed')
    frame, lab = broad(main, cache)
    # All actual G minutes, including the three embargoed ones, must be checked
    # without producing labels for those three or for any test row.
    other = frame.set_index('t')
    gap = sec.loc[(sec.t >= GAP - 36*STEP + 1) & (sec.t < TEST), 't'].values
    require(len(gap) == 3 and not any(t in other.index for t in gap), 'embargo')
    g = [f's_{k}' for k in FLAT]
    _, missing = next(minute_sources(cache, ['spot'], '2024-11', '2024-11'))
    earlier = pd.DataFrame(first_minute(missing['spot'], gap), index=gap, columns=g)
    ref = pd.concat([other[g], earlier]).loc[sec.t].values
    x = sec[['open1', 'high60', 'low60', 'last60', 'buy60', 'sell60']].values
    sec['match'] = (ref == x).all(axis=1).astype(int)
    sec.loc[(sec.status == 'ok') & (sec.match == 0), 'status'] = 'minute_mismatch'
    output.mkdir()
    for name, table in [('cash', sec), ('minute', frame), ('targets60', lab)]:
        table.to_csv(output / (name + '.csv'), index=False, mode='x')
    print(sec.status.value_counts().to_dict(), 'minute rows', len(frame), 'train clock', len(lab))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('do not disable checks')
    run(*map(Path, sys.argv[1:]))
