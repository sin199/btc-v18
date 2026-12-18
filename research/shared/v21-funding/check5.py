"""Independent, offline audit of the daily V21 funding experiment."""
from math import fsum, isclose, isfinite
from statistics import median

import numpy as np
import pandas as pd

STEP = 300_000
SLOT = 96*STEP
DAY = 3*SLOT
MODELS = {"Signal", "Trend", "Carry", "Reverse", "Delay", "Long"}
VALUES = ("gross", "net", "funding", "funded", "stress", "stress_funded")


def _trend(bars, grid):
    """Seed pandas EWM with the simple mean, preserving the full historical origin."""
    t = bars.t.to_numpy()
    assert len(t) and t[0] % DAY == 0 and (np.diff(t) == STEP).all()
    candles = bars.groupby(bars.t//(48*STEP)).agg({"h":"max", "l":"min", "c":"last"})
    candles.index = (candles.index+1) * (48*STEP)

    def smooth(series, n, alpha):
        z = series.dropna()
        assert len(z) >= n
        seed = z.iloc[n-1:].astype(float).copy()
        seed.iat[0] = z.iloc[:n].mean()
        return seed.ewm(alpha=alpha, adjust=False).mean().reindex(candles.index)

    def pct(x, y):
        return (100*x/y).mask(y == 0, 0.)

    c = candles.c
    fast, medium, slow = (smooth(c, n, 2/(n+1)) for n in (20,50,200))
    up, down = candles.h.diff(), -candles.l.diff()
    tr = np.maximum(candles.h, c.shift()) - np.minimum(candles.l, c.shift())
    atr = smooth(tr, 14, 1/14)
    pos = up.where((up > down) & (up > 0), 0.).iloc[1:]
    neg = down.where((down > up) & (down > 0), 0.).iloc[1:]
    plus = pct(smooth(pos, 14, 1/14), atr)
    minus = pct(smooth(neg, 14, 1/14), atr)
    adx = smooth(pct(abs(plus-minus), plus+minus), 14, 1/14)
    long = (c > fast) & (fast > medium) & (medium > slow) & (plus > minus)
    short = (c < fast) & (fast < medium) & (medium < slow) & (plus < minus)
    trend = (long.astype(int)-short.astype(int)).where(adx > 25, 0)

    for col, expected in dict(close=c, ema20=fast, ema50=medium, ema200=slow,
                              di_plus=plus, di_minus=minus, adx14=adx).items():
        a = expected.loc[grid.t].to_numpy()
        assert np.isfinite(a).all(), col
        np.testing.assert_allclose(grid[col], a, rtol=0, atol=1e-8, err_msg=col)
    np.testing.assert_array_equal(grid.trend, trend.loc[grid.t])


def _directions(row, slots):
    # The settlement at T is intentionally absent from both windows.
    t = row.t
    assert all(t-k*SLOT in slots for k in range(1,94)), t
    past = [slots[t-k*SLOT][0] for k in range(1,94)]
    assert all(map(isfinite, past)), t
    recent = fsum(past[:3])/3*10000
    normal = median(past[3:])*10000
    assert abs(recent-row.recent_bp) < 1e-10 and abs(normal-row.normal_bp) < 1e-10, t
    tilt = 0 if abs(normal-recent) <= 1e-10 else 1 if normal > recent else -1
    s = row.trend if tilt == row.trend else 0
    why = ("no_trend" if not row.trend else "flat_rates" if not tilt else
           "pass" if s else "mismatch")
    assert (row.tilt,row.side,row.why) == (tilt,s,why), t
    return dict(Signal=s, Trend=row.trend, Carry=tilt, Reverse=-s, Delay=s, Long=1)


def _cash(row, side, x, y, payments):
    # Expand the fee and slippage products per unit entry notional.
    ratio = y/x
    gross = 10000*side*(y-x)/x
    funding = -10000*side*payments/x
    def after(fee, slip):
        return gross - (fee+slip)*(1+ratio) + gross*(fee*slip)/100_000_000

    net, stress = after(5,2), after(10,5)
    for key, expected in zip(VALUES, (gross,net,funding,net+funding,stress,stress+funding)):
        actual = getattr(row,key)
        assert isclose(actual, expected, abs_tol=1e-7, rel_tol=0), (
            row.t, row.model, key, actual, expected)


def check(bars, slots, grid, book):
    """Validate one venue from decision inputs through all six execution scenarios."""
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    assert len(grid) and (grid.t % DAY == 0).all() and (np.diff(grid.t) == DAY).all()
    assert len(book) == len(MODELS)*len(grid) and set(book.model) == MODELS
    assert not book.duplicated(["t","model"]).any()
    if "venue" in grid and "venue" in book:
        assert grid.venue.nunique() == 1 and book.venue.eq(grid.venue.iat[0]).all()
    _trend(bars,grid)
    ledger = {(r.t,r.model):r for r in book.itertuples()}
    t, o, c, v = (bars[col].to_numpy(copy=False) for col in "tocv")
    for row in grid.itertuples():
        start = row.t
        end = start+DAY
        a = int(np.searchsorted(t,start))
        b = int(np.searchsorted(t,end))-1
        assert t[a] == start and t[b]+STEP == end
        sides = _directions(row, slots)
        assert all(start+n*SLOT in slots for n in (1,2,3)), start
        future = [slots[start+n*SLOT] for n in (1,2,3)]
        assert all(isfinite(rate) and isfinite(mark) and mark>0 for rate,mark,_ in future)
        payments = fsum(rate*mark for rate,mark,_ in future)
        for model, side in sides.items():
            k = a + (2 if model=="Delay" else 1)
            r = ledger.pop((start,model))
            tradable = v[k]>0 and v[b]>0 and 0 < o[k] < np.inf and 0 < c[b] < np.inf
            status = "skip" if not side else "fill" if tradable else "missing"
            assert (r.side,r.status)==(side,status), (start,model,r.side,r.status)
            if side:
                assert (r.entry_ms,r.exit_ms) == (t[k],end), (start,model)
            if status!="fill":
                assert all(pd.isna(getattr(r,key)) for key in VALUES), (start,model)
                assert pd.isna(r.entry) and pd.isna(r.exit), (start,model)
                continue
            assert r.entry == o[k] > 0 and r.exit == c[b] > 0, (start,model)
            _cash(r,side,o[k],c[b],payments)
    assert not ledger
