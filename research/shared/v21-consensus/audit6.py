"""Independent reconstruction of the V21 eight-hour decisions and execution clocks."""
from math import fsum, isclose, isfinite
from statistics import median

import numpy as np
import pandas as pd

STEP = 300_000
SLOT = 96*STEP
DAY = 3*SLOT
CASH = ("gross", "net", "funding", "funded", "stress", "stress_funded")


def _trend(bars, grid, venue):
    """Use SMA-seeded pandas EWM on UTC four-hour closes, with no regime overrides."""
    times = bars.t.to_numpy()
    assert len(times) and times[0] % (48*STEP) == 0 and (np.diff(times) == STEP).all()
    candles = bars.groupby(bars.t//(48*STEP)).agg({"h":"max", "l":"min", "c":"last"})
    candles.index = (candles.index+1) * (48*STEP)

    def smooth(series, n, alpha):
        history = series.dropna()
        assert len(history) >= n
        seeded = history.iloc[n-1:].astype(float).copy()
        seeded.iat[0] = history.iloc[:n].mean()
        return seeded.ewm(alpha=alpha, adjust=False).mean().reindex(candles.index)

    def pct(x, y):
        return (100*x/y).mask(y == 0, 0.)

    c = candles.c
    fast, medium, slow = (smooth(c,n,2/(n+1)) for n in (20,50,200))
    up, down = candles.h.diff(), -candles.l.diff()
    tr = np.maximum(candles.h, c.shift()) - np.minimum(candles.l, c.shift())
    atr = smooth(tr, 14, 1/14)
    pos = up.where((up > down) & (up > 0), 0.).iloc[1:]
    neg = down.where((down > up) & (down > 0), 0.).iloc[1:]
    plus = pct(smooth(pos,14,1/14), atr)
    minus = pct(smooth(neg,14,1/14), atr)
    adx = smooth(pct(abs(plus-minus), plus+minus), 14, 1/14)
    long = (c > fast) & (fast > medium) & (medium > slow) & (plus > minus)
    short = (c < fast) & (fast < medium) & (medium < slow) & (plus < minus)
    trend = (long.astype(int)-short.astype(int)).where(adx > 25, 0)
    for field, series in dict(close=c, adx14=adx, ema20=fast, ema50=medium, ema200=slow,
                              di_plus=plus, di_minus=minus).items():
        expected = series.loc[grid.t].to_numpy()
        assert np.isfinite(expected).all(), field
        key = venue+"_"+field
        if key in grid or field in ("close","adx14"):
            np.testing.assert_allclose(grid[key],expected,rtol=0,atol=1e-8,err_msg=key)
    np.testing.assert_array_equal(grid[venue+"_trend"],trend.loc[grid.t])


def _signals(r, slots, venue):
    t = r.t
    assert all(t-k*SLOT in slots for k in range(1,94)), t
    rates = [slots[t-k*SLOT][0] for k in range(1,94)]
    assert all(map(isfinite,rates)), t
    recent = fsum(rates[:3])/3*10000
    normal = median(rates[3:])*10000
    assert abs(recent-getattr(r,venue+"_recent_bp")) < 1e-10, t
    assert abs(normal-getattr(r,venue+"_normal_bp")) < 1e-10, t

    def tilt(a, b):
        return 0 if abs(b-a)<=1e-10 else 1 if a<b else -1

    assert getattr(r,venue+"_tilt")==tilt(recent,normal), t
    for name in ("bn","by"):
        direction = getattr(r,name+"_trend")
        assert direction in (-1,0,1), t
        a, b = getattr(r,name+"_recent_bp"), getattr(r,name+"_normal_bp")
        assert isfinite(a) and isfinite(b) and getattr(r,name+"_tilt")==tilt(a,b), t
        assert getattr(r,name+"_side")== (direction if direction==tilt(a,b) else 0), t

    # Separately reconstruct the simulated side, including single-venue cases.
    total = r.bn_side + r.by_side
    side = (1 if total>0 else -1 if total<0 else 0)
    if abs(total)==2:
        group = "agree"
    elif total==0:
        group = "opposite" if r.bn_side else "neither"
    elif r.bn_trend != r.by_trend:
        group = "different"
    else:
        group = "split" if r.bn_tilt*r.by_tilt<0 else "flat"
    assert (r.group,r.side)==(group,side), t
    return group,side


def _amounts(x,y,s,payment):
    gross = 10000*s*(y-x)/x
    funding = -10000*s*payment/x
    # Expanded two-leg cost, including the cross term of fee and slippage.
    def after(fee, slip):
        return gross - (fee+slip)*(1+y/x) + gross*(fee*slip)/100_000_000

    net, stress = after(5,2), after(10,5)
    return dict(gross=gross,net=net,funding=funding,funded=net+funding,
                stress=stress,stress_funded=stress+funding)


def check(bars, slots, grid, book, venue):
    """Check one period / venue. No fitted state or imports from strategy code."""
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    assert venue in ("bn","by") and book.venue.eq(venue).all()
    assert len(grid) and (grid.t%SLOT==0).all() and (np.diff(grid.t)==SLOT).all()
    assert len(book)==len(grid)+(grid.t%DAY==0).sum()
    assert not book.duplicated(["t","hours"]).any()
    _trend(bars,grid,venue)
    ledger = {(r.t,r.hours):r for r in book.itertuples()}
    time, o, c, v = (bars[k].to_numpy(copy=False) for k in "tocv")
    for r in grid.itertuples():
        t = r.t
        group,side = _signals(r,slots,venue)
        a = int(np.searchsorted(time,t))
        assert time[a]==t
        for hours in ((8,24) if t%DAY==0 else (8,)):
            key = (t,hours)
            assert key in ledger, key
            row = ledger.pop(key)
            end = t+hours*3600000
            b = int(np.searchsorted(time,end))-1
            assert time[b]+STEP==end, key
            ok_exit = v[b]>0 and 0<c[b]<np.inf
            can_enter = v[a+1]>0 and 0<o[a+1]<np.inf
            status = "skip" if not side else "fill" if ok_exit and can_enter else "missing"
            assert (row.side,row.group,row.status)==(side,group,status), key
            if side:
                assert (row.entry_ms,row.exit_ms)==(t+STEP,end), key
            if status!="fill":
                assert all(pd.isna(getattr(row,k)) for k in (*CASH,"entry","exit","delay_funded")), key
                continue
            assert row.entry==o[a+1] and row.exit==c[b], key
            due = range(t+SLOT,end+1,SLOT)
            assert all(at in slots for at in due), key
            future = [slots[at] for at in due]
            assert all(isfinite(rate) and 0<mark<np.inf for rate,mark,_ in future), key
            payment = fsum(rate*mark for rate,mark,_ in future)
            expected = _amounts(o[a+1],c[b],side,payment)
            if v[a+2]>0 and 0<o[a+2]<np.inf:
                expected["delay_funded"] = _amounts(o[a+2],c[b],side,payment)["funded"]
            else:
                assert pd.isna(row.delay_funded), key
            for name, value in expected.items():
                assert isclose(getattr(row,name),value,abs_tol=1e-7,rel_tol=0), (key,name)
    assert not ledger
