"""Frozen signal clocks and independently validated, trade-price minute bars."""
from contextlib import chdir
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LEGACY = ROOT / 'codex-b/versions'
W10 = HERE.parent / 'w10-launch/results'
W09 = HERE.parent / 'w09-diagnosis/results'
sys.path.insert(0, str(LEGACY))
from measure import BAR_MS, D, T, net_bp, settlement
from common import N, load

MINUTE = 60_000
PERIODS = {'prior': (95, 275), 'main': (275, 365)}
HISTORY = HERE.parent / 'w05-absorption/history/minutes.csv.gz'


def read(path):
    return pd.read_csv(path, float_precision='round_trip')


def signals():
    clean = read(W10 / 'alerts.csv.gz').query("method == 'Clean'").copy()
    check = read(W09 / 'calls.csv.gz').query("policy == 'Clean'")
    cols = ['venue', 'period', 'i', 'side', 'close', 'entry', 'finish', 'net_bp']
    keys = ['venue', 'period', 'i']
    pd.testing.assert_frame_equal(clean[cols].sort_values(keys).reset_index(drop=True),
                                  check[cols].sort_values(keys).reset_index(drop=True))
    counts = read(W10 / 'timing.csv').query("method == 'Clean'")
    assert counts.query("period in ['tail','extra']").sent.sum() == 0
    assert len(clean) == counts.sent.sum() and set(clean.period) == set(PERIODS)
    legacy = read(LEGACY / 'results/alerts.csv.gz')
    legacy = legacy[legacy.method.isin(['V15', 'V16', 'V17.1'])].copy()
    legacy = legacy.rename(columns={'s': 'side', 'net': 'net_bp', 'funded': 'funded_net_bp'})
    legacy['period'] = 'main'
    np.testing.assert_array_equal(legacy.ts_ms, T + (legacy.i + 1) * BAR_MS)
    combined = pd.concat([clean, legacy], ignore_index=True)
    result = combined[cols + ['method', 'funded_net_bp']].rename(columns={'method': 'source'})
    assert not result.duplicated(['venue', 'source', 'i']).any()
    assert result.side.isin([-1, 1]).all()
    for period, (lo, hi) in PERIODS.items():
        assert result[result.period == period].i.between(lo*D, hi*D-13).all()
    return result.sort_values(['venue', 'source', 'period', 'i']).reset_index(drop=True)


def windows(rows):
    # Earliest possible trade is on the open of i+2.
    return np.unique(rows.i.to_numpy()[:, None] + np.arange(2, 13))


def okx_minutes():
    early = read(HISTORY)
    assert early.t.is_unique and early.t.is_monotonic_increasing
    early = early.set_index('t').reindex(T + np.arange(184*D*5) * MINUTE)
    late = np.load(ROOT / 'okx-minute.npz')['a'].reshape(-1, 12)
    prices = early[['o', 'h', 'l', 'c']].assign(v=early.sats / 1e8).to_numpy()
    first = np.r_[early['first'], late[:, 1]]
    last = np.r_[early['last'], late[:, 2]]
    trades = np.r_[early.trades, late[:, 0]]
    ok = np.r_[early.consecutive == 1, np.ones(len(late), bool)]
    ok &= (last - first + 1 == trades) & (trades > 0)
    ok[1:] &= first[1:] == last[:-1] + 1
    values = np.vstack([prices, late[:, 3:8]])
    values[~ok] = np.nan
    return values.reshape(N, 5, 5)


def market(venue, rows, folder=HERE):
    with chdir(ROOT):
        bars = load(venue)
    needed = windows(rows)
    if venue == 'bn':
        frame = read(folder / 'bn-minutes.csv.gz')
        times = bars[needed, 0, None].astype('int64') + np.arange(5) * MINUTE
        np.testing.assert_array_equal(frame.t, times.ravel())
        minute = frame[['o', 'h', 'l', 'c', 'v']].to_numpy().reshape(-1, 5, 5)
        with np.load(ROOT / 'minute.npz') as ref:
            np.testing.assert_array_equal(minute[:, :, 3], ref['c'][needed])
            np.testing.assert_allclose(minute[:, :, 4], ref['v'][needed], rtol=1e-7, atol=1e-6)
    else:
        assert venue == 'okx'
        minute = okx_minutes()[needed]
    o, h, l, c, v = minute.transpose(2, 0, 1)
    checked = np.column_stack([o[:, 0], h.max(1), l.min(1), c[:, -1]])
    valid = (checked == bars[needed, 1:5]).all(1)
    valid &= np.isclose(v.sum(1), bars[needed, 5], atol=1e-6, rtol=1e-7)
    valid &= ((h >= np.maximum(o, c)) & (l <= np.minimum(o, c)) & (v > 0) & (l > 0)).all(1)
    valid &= np.isfinite(minute).all((1, 2))
    # Keep price arithmetic in tenths of a USDT. Reject off-grid input.
    bar_ticks = np.rint(bars[:, 1:5] * 10).astype('int64')
    np.testing.assert_allclose(bar_ticks, bars[:, 1:5]*10, atol=1e-6, rtol=0)
    tape = {}
    for j, good, block in zip(needed, valid, minute):
        if good:
            ticks = (block[:, :4]*10).round().astype('int64')
            if not np.allclose(ticks, block[:, :4]*10, atol=1e-6, rtol=0):
                raise ValueError(f'Off-grid minute in {venue} at {j}')
            tape[j] = ticks.tolist()
    coverage = pd.DataFrame(dict(venue=venue, i=needed, minute_ok=valid))
    return bars, bar_ticks, tape, coverage
