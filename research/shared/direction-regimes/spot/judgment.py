"""Fixed clocks and transparent accounting after the RG05 prediction commit."""
from hashlib import sha256
from pathlib import Path
import numpy as np
import pandas as pd

from spot.source import END, HERE, ROOT, TEST, require, stamps

QUOTES = '2a811c10e4520eb2037135af27f682a8d03febab99705b6ca1c5cad0d970b3de'
WAVES = '2deba5985c777652acfc9a52260a077542327c9170e8fe403989a03dfc485b74'
RIVALS = ['P', 'U', 'G', 'Z', 'trend', 'fade', 'cash', 'cash_fade', 'buy', 'sell',
          'long_only', 'short_only']
SMALL = ['small_um', 'small_cash', 'broad_um', 'broad_cash']
RANKED = ['G', 'U', 'P', 'X']
SIDES = [('all', 0), ('long', 1), ('short', -1)]
LAGS = (150, 330)
EARLIER = (120, 300)
MONTHS = pd.period_range('2024-12', '2026-11', freq='M').astype(str)


def read_pinned(path, digest):
    require(sha256(path.read_bytes()).hexdigest() == digest, path)
    return pd.read_csv(path, float_precision='round_trip')


def market(times):
    r = read_pinned(ROOT/'tape/results/quotes.csv.gz', QUOTES)
    require(len(r) == 3920, 'quote cohort')
    prices = {}
    for lag in LAGS + EARLIER:
        a = r.loc[r.lag == lag]
        require(a.t.tolist() == stamps(), 'quotes out of order')
        a = a.loc[a.t >= TEST].reset_index(drop=True)
        require(np.array_equal(a.t, times) and (a.t + 2140000 <= END).all(), 'price alignment')
        require((((a.entry > 0) & (a.end > 0)).astype(int) == a.valid).all(), 'price flags')
        for col, d in [('entry', lag), ('end', lag + 1800)]:
            valid = a[col] > 0
            dt = a[col+'_ms'] - a.t - d*1000
            require(dt[valid].between(0, 9999).all(), 'price wait')
        prices[lag] = a
    waves = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    waves = waves.loc[(waves.touch >= TEST) & (waves.touch < END)].reset_index(drop=True)
    require(waves.side.isin([-1, 1]).all() and waves.touch.diff().dropna().ge(3600000).all(),
            'market waves')
    return prices, waves


def replay_signals(f):
    """Tuple is predicted sign, population mask, delays. Zero counts as wrong on full clocks."""
    ones = np.ones(len(f), bool)
    arms = {}
    for key in ['X'] + RIVALS + SMALL:
        arm = np.sign(f[key].values).astype(int)
        arms[key] = (arm, ones, LAGS + EARLIER if key in SMALL + ['G'] else LAGS)
    for k in RANKED:
        arms[k+'_keep'] = arms[k][0], f[k+'_keep'].eq(1).values, LAGS
    arms['G_book'] = arms['G'][0], f.screen.eq(1).values, LAGS
    for k in ('P', 'U', 'G'):
        arms[k+'_on_X'] = arms[k][0], f.X_keep.eq(1).values, LAGS
    return arms


def marks(s, q):
    """All monetary amounts are basis points per nominal entry amount."""
    a = q.entry.values
    b = q.end.values
    ok = q.valid.eq(1).values
    valid = ok & (s != 0)
    right = valid & (s*(b-a) > 0)
    start = q.hit_sec.values
    pre = q.pre_sec.values >= 0
    full = valid & q.full.eq(1).values
    lead = full & ~pre & (start >= 300) & (start < 1800)
    side = s*q.side.values
    early = lead & (side > 0) & right
    explain = dict(unknown=~full, previous=full & pre, too_fast=full & ~pre & (start >= 0) & (start < 300),
                   untouched=full & ~pre & (start < 0), tied=lead & (side == 0), opposite=lead & (side < 0),
                   reversed=lead & (side > 0) & ~right, early=early)
    require(np.all(np.sum(list(explain.values()), axis=0) == 1), 'incomplete first passage attribution')
    cash = valid & np.isfinite(q.carry_bp.values)
    ratio = b / np.maximum(a, 1)
    gross = np.where(cash, 10000. * s * (ratio - 1.), np.nan)
    funding = np.where(cash, s * q.carry_bp.values, np.nan)
    net = gross - funding - 7*(1 + ratio)
    stress = gross - funding - 15*(1 + ratio)
    return dict(right=right, missing=~ok, flat=ok & (a == b), abstain=(s == 0), **explain, priced=cash,
                positive=(net > 0), gross_bp=gross, funding_bp=funding, net_bp=net, stress_bp=stress)


def totals(d, mask):
    result = dict(n=int(mask.sum()))
    for key, values in d.items():
        subset = values[mask]
        if key.endswith('_bp'):
            v = subset[np.isfinite(subset)]
            result[key] = v.mean() if len(v) else np.nan
        else:
            result[key] = int(subset.sum())
    result['rate'] = result['right']/result['n'] if result['n'] else np.nan
    return result


def wave_responses(t, s, mask, lag, waves, shift=0):
    """One pre-existing wave can match at most one G alert given its hour-long cooldown."""
    a = mask & (s != 0)
    clocks = t[a] + lag*1000
    require(np.all(np.diff(clocks) >= 3600000), 'cooldown lost')
    touch = waves.touch.values + shift*1000
    at = np.searchsorted(clocks, touch - 300000, side='right') - 1
    out = np.zeros(len(touch), int)
    if len(clocks):
        known = (at >= 0) & (clocks[at] >= touch - 1800000)
        out[known] = s[a][at[known]]
    return out


def predictions(folder):
    with (HERE/'LOCK.sha256').open() as f:
        locks = {p: h for h, p in (r.split() for r in f)}
    d = read_pinned(Path(folder)/'decisions.csv', locks['locked/decisions.csv'])
    require(d.t.tolist() == [t for t in stamps() if t >= TEST], 'wrong decision list')
    return d
