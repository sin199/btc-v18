"""Audit the daily V21 funding study independently of the scoring implementation."""
from collections import defaultdict
from datetime import datetime, timezone
from math import fsum

import numpy as np

DAY = 86_400_000
START, END = 1640995200000, 1797379200000
WINDOWS = {"early": (1585699200000, START), "binance": (START, END), "bybit": (START, END)}
MODELS = {"Signal", "Trend", "Long", "Carry", "Reverse", "Delay"}


def _same(actual, expected, key):
    np.testing.assert_allclose(actual, expected, atol=1e-8, rtol=0, err_msg=str(key))


def _mean(x):
    return fsum(x)/len(x) if len(x) else np.nan


def _summary(rows, reported):
    fills = rows[rows.status=="fill"]
    assert reported.days == len(rows) and reported.fills == len(fills)
    valued = sorted(fills.funded.dropna())
    ndays = len(valued) + int((rows.status=="skip").sum())
    expected = dict(gross=_mean(fills.gross), net=_mean(fills.net), trade_bp=_mean(valued),
                    day_bp=fsum(valued)/ndays if ndays else np.nan, ex_top3=_mean(valued[:-3]),
                    stress_bp=_mean(fills.stress_funded.dropna()))
    for col, result in expected.items():
        _same(getattr(reported,col), result, (reported.period, reported.model, col))


def _daily(signal, trend):
    # Preserve calendar slots even where the statistic has no denominator.
    n = len(signal)
    trades = np.full(n, np.nan)
    gap = np.full(n, np.nan)
    pools = defaultdict(list)
    for j, (s, r) in enumerate(zip(signal.itertuples(), trend.itertuples())):
        assert s.t == r.t
        if s.status=="fill":
            trades[j] = s.funded
        a = 0. if s.status=="skip" else trades[j]
        b = 0. if r.status=="skip" else r.funded if r.status=="fill" else np.nan
        if not (np.isfinite(a) and np.isfinite(b)):
            continue
        gap[j] = a
        if r.status=="fill":
            assert r.side in (-1,1) and (s.status=="skip" or s.side==r.side)
            date = datetime.fromtimestamp(r.t//1000, tz=timezone.utc)
            pools[date.year, (date.month-1)//3, r.side].append((j,b))
        else:
            assert s.status=="skip"
    # Within each pool the expected number selected is the actual Signal count.
    for members in pools.values():
        k = sum(1 for j,_ in members if np.isfinite(trades[j]))
        for j, value in members:
            gap[j] -= value*k/len(members)
    return {"trade_bp": trades, "gap_day_bp": gap}


def _check_ci(daily, reported, starts):
    n = len(daily)
    lengths = np.minimum(28, n-np.arange(0,n,28))
    valid = np.isfinite(daily)

    def block_sums(x):
        # Include 27 wrapped days so even a block starting on the last day fits.
        prefix = np.cumsum(np.r_[0.,x,x[:27]])
        return (prefix[starts+lengths]-prefix[starts]).sum(axis=1)

    counts = block_sums(valid)
    usable = counts>0
    assert reported.valid == usable.sum()
    means = block_sums(np.where(valid,daily,0.))[usable]/counts[usable]
    lo, hi = np.percentile(means,[.625,99.375]) if len(means) else (np.nan,np.nan)
    _same([reported.estimate, reported.lo, reported.hi], [_mean(daily[valid]),lo,hi],
          (reported.period,reported.metric))


def check(book, summary, intervals):
    """Verify all 18 aggregates and four pre-specified 98.75% intervals."""
    if not __debug__:
        raise RuntimeError("Enable assertions to audit results")
    assert book.status.isin(["skip","fill","missing"]).all()
    assert set(book.period)==set(WINDOWS) and set(book.model)==MODELS
    totals = {(r.period,r.model):r for r in summary.itertuples()}
    tests = {(r.period,r.metric):r for r in intervals.itertuples()}
    assert len(totals)==len(summary)==len(WINDOWS)*len(MODELS)
    assert len(tests)==len(intervals)==4
    for period, (first, end) in WINDOWS.items():
        days = np.arange(first,end,DAY)
        groups = book[book.period==period].groupby("model")
        assert set(groups.groups)==MODELS
        data = {}
        for model, rows in groups:
            rows = rows.sort_values("t")
            np.testing.assert_array_equal(rows.t, days)
            _summary(rows, totals.pop((period,model)))
            data[model] = rows
        if period=="early":
            continue
        n = len(days)
        starts = np.random.default_rng(2105).integers(n,size=(10000,(n+27)//28))
        for metric, daily in _daily(data["Signal"], data["Trend"]).items():
            _check_ci(daily, tests.pop((period,metric)), starts)
    assert not totals and not tests
