"""Block decoder for the archived 14-day contrasts. Prices in cents, quantities in milli-BTC."""
from hashlib import file_digest
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from spot.mismatch.fetch import LOC, ROOT, pairs, url
from spot.source import require, DAY, STEP, pinned

FIELDS = ['open', 'high', 'low', 'close', 'volume', 'taker_buy', 'count']


def file(path, expected):
    with path.open('rb') as f:
        require(file_digest(f, 'sha256').hexdigest() == expected, path)
    return path


def ticks(a, factor):
    x = np.asarray(a)*factor
    require(np.isfinite(x).all() and np.max(np.abs(x-np.rint(x))) < 1e-5, 'missing or fractional tick')
    return np.rint(x).astype(np.int64)


def bars(path):
    cols = 'open_time open high low close close_time volume count taker_buy_volume'.split()
    a = pd.read_csv(path, usecols=cols, float_precision='round_trip')
    require(a.open_time.is_unique and a.open_time.is_monotonic_increasing and
            (a.open_time % STEP == 0).all() and (a.close_time == a.open_time+STEP-1).all(), path)
    x = np.column_stack([ticks(a[FIELDS[:4]], 100), ticks(a[['volume','taker_buy_volume']], 1000),
                         ticks(a['count'], 1)])
    return pd.DataFrame(x, index=a.open_time, columns=FIELDS)


def references(cache, clocks):
    idx = np.asarray(clocks)
    require(np.unique(idx).size == len(idx), 'overlap')
    groups = pd.Series(idx, index=pd.to_datetime(idx, unit='ms', utc=True).strftime('%Y-%m'))
    records = pd.read_csv(pinned('sources.csv')).query("tag == 'perp'").set_index('month')
    acc = []
    for key, group in groups.groupby(level=0):
        path = file(cache/f'perp-{key}.zip', records.at[key, 'sha256'])
        acc.append(bars(path).loc[group.to_numpy()])
    return pd.concat(acc).loc[idx]


def events(path, kind, start):
    """Read matches without the production C++ parser. Ties sorted by native id."""
    raw = kind == 'trades'
    fields = (['id', 'price', 'qty', 'time', 'is_buyer_maker'] if raw else
              ['agg_trade_id', 'price', 'quantity', 'transact_time', 'is_buyer_maker'])
    out = np.zeros((1440, 7), dtype=np.int64)
    seen = np.zeros(1440, dtype=bool)
    first = np.full(1440, start+DAY, dtype=np.int64)
    last = np.zeros(1440, dtype=np.int64)
    last_id = -1
    with pd.read_csv(path, usecols=fields, chunksize=220000) as chunks:
        for chunk in chunks:
            require(not chunk.isna().any().any() and chunk[fields[-1]].dtype == bool, 'wire format')
            ids = chunk[fields[0]].to_numpy()
            require(ids[0] > last_id and (np.diff(ids) > 0).all(), path)
            last_id = ids[-1]
            ts = chunk[fields[3]].to_numpy()
            require((ts >= start).all() and (ts < start+DAY).all(), 'out of day')
            p = ticks(chunk.price, 100)
            v = ticks(chunk[fields[2]], 1000)
            buy = ~chunk.is_buyer_maker.to_numpy()
            require((p > 0).all() and (v > 0).all(), 'nonpositive')
            if (np.diff(ts) < 0).any():
                ix = np.argsort(ts, kind='stable')
                ts, p, v, buy = ts[ix], p[ix], v[ix], buy[ix]
            m = (ts-start)//STEP
            begin = np.r_[0, np.flatnonzero(np.diff(m))+1]
            end = np.r_[begin[1:], len(m)]-1
            j = m[begin]
            a, b = ts[begin] < first[j], ts[end] >= last[j]
            out[j[a], 0], first[j[a]] = p[begin[a]], ts[begin[a]]
            out[j[b], 3], last[j[b]] = p[end[b]], ts[end[b]]
            out[j, 1] = np.maximum(out[j, 1], np.maximum.reduceat(p, begin))
            low = np.minimum.reduceat(p, begin)
            out[j, 2] = np.where(seen[j], np.minimum(out[j, 2], low), low)
            out[j, 4] += np.add.reduceat(v, begin)
            out[j, 5] += np.add.reduceat(v*buy, begin)
            out[j, 6] += end-begin+1
            seen[j] = True
    return out


def daily(cache, month, output, source):
    source = pd.read_csv(source).set_index(['day', 'kind'])
    require(len(source) == 42 and source.index.is_unique, 'daily file list')
    stats = pd.read_csv(LOC.parent/'quality/review/by_day.csv').set_index('day')
    days = [(day, pair[0], role) for pair in pairs() for day, role in zip(pair, ['outlier','matched'])]
    midnight = np.array([pd.Timestamp(day, tz='UTC').value//1000000 for day, _, _ in days])
    times = midnight[:,None] + np.arange(1440)*STEP
    official = references(month, times.ravel()).values.reshape(-1, 1440, 7)
    totals, differences, gaps, raw_rows = [], [], [], []
    for (day, control, role), keys, ref in zip(days, times, official, strict=True):
        sources = {}
        for kind in ['trades', 'aggTrades', '1m']:
            row = source.loc[day, kind]
            link = url(day, kind)
            require(row.url == link and row.pair == control and row.role == role, link)
            path = file(cache/link.rsplit('/', 1)[-1], row.sha256)
            if kind == '1m':
                frame = bars(path)
                require(np.array_equal(frame.index, keys), (day, 'day keys'))
                sources[kind] = frame.values
            else:
                sources[kind] = events(path, kind, keys[0])
        require(sources['trades'][:, 6].sum() == stats.at[day, 'records'] and
                ref[:, 6].sum() == stats.at[day, 'minute_count'], day)
        raw = sources['trades']
        raw_rows.append(pd.DataFrame(raw, columns=FIELDS, index=keys))
        for kind, x in sources.items():
            n = 6 if kind == 'aggTrades' else 7
            cols = FIELDS[:n]
            change = x[:, :n] - ref[:, :n]
            flag = change != 0
            when = flag.any(1)
            info = dict(day=day, role=role, pair=control, kind=kind)
            totals.append(dict(**info, mismatches=sum(when), ohlc=flag[:, :4].any(1).sum(),
                               qty=flag[:, 4].sum(), taker=flag[:, 5].sum(),
                               records=int(x[:, 6].sum()), empty=int((x[:, 6] == 0).sum()),
                               count_diff=int(flag[:, 6].sum()) if n == 7 else -1,
                               delta_count=int(change[:, 6].sum()) if n == 7 else 0,
                               delta_qty=int(change[:, 4].sum()), delta_taker=int(change[:, 5].sum()),
                               max_close=int(abs(change[:, 3]).max())))
            for i in np.flatnonzero(when):
                record = dict(**info, utc_min=i, ms=keys[i], cols='|'.join(np.array(cols)[flag[i]]))
                differences.append({**record, **dict(zip(cols, change[i]))})
            if kind == 'trades':
                for a in np.split(np.flatnonzero(when), np.flatnonzero(np.diff(np.flatnonzero(when)) > 1)+1):
                    if len(a):
                        gaps.append(dict(day=day, role=role, start_ms=keys[a[0]], end_excl_ms=keys[a[-1]]+STEP,
                                         minutes=len(a), qty_delta=change[a,4].sum(),
                                         cnt_delta=change[a,6].sum(), price=flag[a,:4].any(1).sum()))
        print(day, role, totals[-3]['mismatches'], totals[-2]['mismatches'], totals[-1]['mismatches'], flush=True)
    output.mkdir()
    pd.DataFrame(totals).to_csv(output/'days.csv', index=False)
    pd.DataFrame(gaps).to_csv(output/'runs.csv', index=False)
    pack = {'method':'gzip','mtime':0,'compresslevel':8}
    pd.DataFrame(differences).to_csv(output/'delta.csv.gz', index=False, float_format='%.0f', compression=pack)
    pd.concat(raw_rows).sort_index().to_csv(output/'minute.csv.gz', index_label='ms', compression=pack)


if __name__ == '__main__':
    daily(*map(Path, sys.argv[1:]))
