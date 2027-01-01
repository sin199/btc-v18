"""Reconstruct paired direction counts and clusters from the locked votes and price tapes.

Run in the repository with python3 -B recount.py. The optional positional path
points to the T9 directory if the script is run from a scratch copy.
"""
import csv
from itertools import groupby
from pathlib import Path
import sys

import numpy as np
import pandas as pd

MINUTE = 60_000
H = (30, 45, 60)
V = ('bn', 'okx')
KEYS = ('period', 'venue', 'h', 'delay', 'n', 'hits', 'fixed', 'broken',
        'blocked_wrong', 'blocked_right', 'rows3_g2', 'rows3_t9')


def ms(utc):
    return int(pd.Timestamp(utc, tz='UTC').value // 1_000_000)


# ISO times are close times. Each row spans exactly five minutes.
WINDOWS = {
    '90d': ('2026-09-17 01:05', '2026-12-15 23:00', (0, 2, 5)),
    'recent': ('2026-12-17 00:05', '2026-12-31 11:25', (0, 5)),
    'extra': ('2026-12-31 13:35', '2027-01-01 00:25', (0, 2, 5)),
}


def minute_history(root, venue):
    name, filename, width = (('minute.npz', 'binance.bin', 10) if venue == 'bn'
                             else ('okx-minute.npz', 'okx.bin', 9))
    with np.load(root / name, allow_pickle=False) as a:
        price = a['c'] if venue == 'bn' else a['a'][:, :, 6]
    bars = np.fromfile(root / filename, '<f8').reshape(-1, width)[-len(price):]
    # Bind the minute clock to the separate archive timestamp and closing quote.
    np.testing.assert_array_equal(bars[:, 4], price[:, -1])
    assert (np.diff(bars[:, 0]) == 5*MINUTE).all()
    assert bars[-1, 0] + 5*MINUTE == ms('2026-12-16 00:00')
    index = bars[:, 0, None].astype('int64') + MINUTE*np.arange(1, 6)
    return pd.Series(price.ravel(), index=index.ravel())


def market(here, period, venue):
    if period == '90d':
        price = minute_history(here.parents[2], venue)
    else:
        path = (here.parent/'d8'/'flow'/'inputs'/(venue+'.csv.gz') if period == 'recent'
                else here/'snapshot'/(venue+'-1m.csv.gz'))
        data = pd.read_csv(path, usecols=['t', 'close', 'volume'], float_precision='round_trip')
        assert (data.volume > 0).all()
        price = data.set_index('t').close
    unit = MINUTE*(5 if period == 'recent' else 1)
    assert (np.diff(price.index) == unit).all() and (price.index % unit == 0).all()
    assert np.isfinite(price).all() and (price > 0).all()
    return price


def clustered(wrong):
    # Each eligible row must have three issued, priced and incorrect directions.
    return sum(n for is_wrong, run in groupby(wrong.all(axis=1))
               if is_wrong and (n := sum(1 for _ in run)) >= 3)


def recount(here):
    cols = ['period', 'venue', 'h', 't', 'g2', 't9', 'w']
    votes = pd.read_csv(here/'locked.csv.gz', usecols=cols)
    assert set(votes.period) == set(WINDOWS) and set(votes.venue) == set(V)
    assert set(votes.h) == set(H) and not votes.duplicated(cols[:4]).any()
    assert votes[['g2', 't9', 'w']].isin([-1, 0, 1]).all().all()
    assert (votes.g2.abs() == votes.t9.abs()).all()
    assert (votes.w == votes.g2.where(votes.g2 == votes.t9, 0)).all()
    for period, (start, stop, delays) in WINDOWS.items():
        slots = np.arange(ms(start), ms(stop)+1, 5*MINUTE)
        for venue in V:
            data = votes.loc[(votes.period == period) & (votes.venue == venue)]
            data = data.sort_values(['t', 'h'])
            np.testing.assert_array_equal(data.t, np.repeat(slots, 3))
            np.testing.assert_array_equal(data.h, np.tile(H, len(slots)))
            raw, cand, wait = (data[k].to_numpy().reshape(-1, 3) for k in cols[4:])
            px = market(here, period, venue)
            for delay in delays:
                t = slots + delay*MINUTE
                initial = px.reindex(t).to_numpy()
                final = np.column_stack([px.reindex(t+h*MINUTE).to_numpy() for h in H])
                expected_missing = np.zeros_like(final, dtype=bool)
                if period == '90d' and delay:
                    expected_missing[-1, -1] = True
                np.testing.assert_array_equal(np.isnan(final), expected_missing)
                assert np.isfinite(initial).all()
                valid = (raw != 0) & np.isfinite(final)
                blocked = valid & (wait == 0)
                delta = final-initial[:, None]
                old, new = (valid & (d*delta > 0) for d in (raw, cand))
                fields = [valid, new, new & ~old, old & ~new, blocked & ~old, blocked & old]
                counts = np.stack([f.sum(axis=0) for f in fields], axis=1)
                before, after = (clustered(valid & ~hit) for hit in (old, new))
                for h, count in zip(H, counts, strict=True):
                    yield period, venue, h, delay, *count, before, after


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent
    rows = list(recount(root))
    assert len(rows) == 48
    out = csv.writer(sys.stdout, lineterminator='\n')
    out.writerow(KEYS)
    out.writerows(rows)
