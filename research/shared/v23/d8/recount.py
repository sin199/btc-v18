"""Independent D8 90-day recount from votes, minute closes and raw funding."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MINUTE = 60_000
SLOT = 480 * MINUTE
BEGIN = int(pd.Timestamp('2026-09-17', tz='UTC').timestamp()) * 1000
END = BEGIN + 90 * 1440 * MINUTE
MODELS = ('g2', 'd8', 'r', 'm')
HORIZONS = (30, 45, 60)


def market(venue):
    # Index every observation by the end of its minute. Check each 5m boundary
    # against the separate OHLC archive before using the inner minutes.
    size = 90 * 288
    if venue == 'bn':
        with np.load(ROOT / 'minute.npz', allow_pickle=False) as z:
            minute = z['c'][-size:]
        tape = np.fromfile(ROOT / 'binance.bin', '<f8').reshape(-1, 10)[-size:]
    else:
        with np.load(ROOT / 'okx-minute.npz', allow_pickle=False) as z:
            minute = z['a'][-size:, :, 6]
        tape = np.fromfile(ROOT / 'okx.bin', '<f8').reshape(-1, 9)[-size:]
    np.testing.assert_array_equal(tape[:, 0], np.arange(BEGIN, END, 5 * MINUTE))
    np.testing.assert_array_equal(minute[:, -1], tape[:, 4])
    if not ((minute >= tape[:, 3, None]) & (minute <= tape[:, 2, None])).all():
        raise ValueError('Minute close outside the archived range')
    close = pd.Series(minute.ravel(), index=np.arange(BEGIN + MINUTE, END + 1, MINUTE))
    marks = pd.Series(tape[:, -1], index=tape[:, 0].astype('int64') + 5 * MINUTE)

    source = ROOT / 'codex-b'
    rates = pd.read_csv(source / 'data' / f'{venue}-funding.csv', float_precision='round_trip')
    tail = pd.read_csv(source / 'versions' / 'last-funding.csv', float_precision='round_trip')
    rates = pd.concat([rates, tail.loc[tail.venue == venue, rates.columns]], ignore_index=True)
    rates.index = (rates.ts_ms / SLOT).round().astype('int64') * SLOT
    if not (abs(rates.index - rates.ts_ms) <= 1000).all():
        raise ValueError('Unexpected funding timestamp')
    rates = rates.loc[BEGIN + SLOT:END]
    np.testing.assert_array_equal(rates.index, np.arange(BEGIN + SLOT, END + 1, SLOT))
    mark = rates.mark.fillna(marks)
    if not (mark > 0).all() or not np.isfinite(mark * rates.rate).all():
        raise ValueError('Invalid funding settlement')
    # Subtract cumulative funding at entry from that at exit to include only
    # settlements strictly after entry and at or before exit.
    accrued = (mark * rates.rate).reindex(close.index, fill_value=0.).cumsum()
    return close, accrued


def tally(votes, horizon, delay, close, accrued):
    start = votes.t.to_numpy() + delay * MINUTE
    end = start + horizon * MINUTE
    p = close.reindex(start).to_numpy()
    q = close.reindex(end).to_numpy()
    due = accrued.reindex(end).to_numpy() - accrued.reindex(start).to_numpy()
    priced = np.isfinite(p) & np.isfinite(q)
    base = votes.g2.to_numpy()
    correct = (q - p) * base > 0
    for model in MODELS:
        s = votes[model].to_numpy(dtype='int64')
        sent = s != 0
        on = priced & sent
        blocked = priced & ~sent & (base != 0)
        hit = (q - p) * s > 0
        result = dict(model=model, issued=sent.sum(), n=on.sum(), hits=hit.sum(),
                      fixed=(hit & ~correct).sum(), broken=(on & ~hit & correct).sum(),
                      blocked_wrong=(blocked & ~correct).sum(), blocked_right=(blocked & correct).sum())
        for fee, slip in ((5, 2), (10, 5)):
            # P&L per BTC in quote currency, then normalize by entry reference.
            buy = np.where(s > 0, p, q) * (1 + slip / 10000)
            sell = np.where(s > 0, q, p) * (1 - slip / 10000)
            paid = (buy + sell) * fee / 10000
            bp = 10000 * (sell - buy - paid - s * due) / p
            result[f'net{2 * (fee + slip)}'] = bp[on].mean() if on.any() else np.nan
        yield result


def recount(locked):
    data = locked.loc[locked.period == '90d']
    slots = np.arange(BEGIN + 5 * MINUTE, END - 60 * MINUTE + 1, 5 * MINUTE)
    if (len(data) != 6 * len(slots) or not data[list(MODELS)].isin([-1, 0, 1]).all().all()
            or not (data.g2.abs() == data.d8.abs()).all()
            or not (data.g2.abs() == data.r.abs()).all()
            or not ((data.m == data.g2) | (data.m == 0)).all()):
        raise ValueError('Invalid votes or changed coverage')
    for venue in ('bn', 'okx'):
        close, accrued = market(venue)
        for h in HORIZONS:
            group = data.loc[(data.venue == venue) & (data.h == h)].sort_values('t')
            np.testing.assert_array_equal(group.t, slots)
            for delay in (0, 2, 5):
                for row in tally(group.iloc[12:], h, delay, close, accrued):
                    yield dict(venue=venue, h=h, delay=delay, **row)


if __name__ == '__main__':
    votes = pd.read_csv(HERE / 'locked.csv.gz', usecols=['period', 'venue', 't', 'h', *MODELS])
    pd.DataFrame(recount(votes)).to_csv(sys.stdout, index=False, float_format='%.6f')
