"""Causal trigger stream and strictly scoped historical delivery paths."""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from data import M, CUT, EPOCH, check

FEATURES = ("gap", "width", "range5", "location",
            "pr5", "pr60", "pf5", "pf60", "pv", "sr5", "sr60", "sf5", "sf60", "sv")


def edges(perp, spot, i):
    check(i.min() >= 65 and i.max() <= min(len(perp), len(spot)), "bar bounds")
    valid = np.ones(len(i), dtype=bool)
    for bars in (perp, spot):
        bad = np.r_[0, np.cumsum(bars[:, 4] <= 0)]
        valid &= bad[i] == bad[i-65]

    def extremes(start, length):
        high = sliding_window_view(perp[:, 1], length)[i-start].max(axis=1)
        low = sliding_window_view(perp[:, 2], length)[i-start].min(axis=1)
        return high, low

    h, l = extremes(65, 60)
    top, bottom = extremes(5, 5)
    p = perp[i-1, 3]
    spread = h-l
    gap = np.minimum(h-p, p-l)
    eligible = (valid & (top < h) & (bottom > l) & (spread*10000 >= 20*p) &
                (gap*10000 >= 3*p) & (gap*10000 <= 25*p) & (gap*4 <= spread))
    return valid, np.where(eligible, np.where(h-p < p-l, 1, -1), 0), h, l, top, bottom


def cooldown(index, edge):
    selected = []
    next_minute = -1
    for k in np.flatnonzero(edge):
        if index[k] >= next_minute:
            selected.append(k)
            next_minute = index[k]+60
    return np.asarray(selected, dtype=int)


def features(bars, i):
    p = bars[i-1, 3]
    r5, r60 = (10000*(p/bars[i-n-1, 3]-1) for n in (5, 60))
    volume, buy = (np.r_[0, np.cumsum(bars[:, col])] for col in (4, 5))
    v5, v60 = (volume[i]-volume[i-n] for n in (5, 60))
    flow5 = 2*(buy[i]-buy[i-5])/v5-1
    flow60 = 2*(buy[i]-buy[i-60])/v60-1
    v = np.log(12*v5/(volume[i-5]-volume[i-65]))
    return r5, r60, flow5, flow60, v


def pool(perp, spot):
    times = np.arange(CUT[0], CUT[-1]-36*M+1, 5*M)
    i = (times-EPOCH)//M
    valid, e, h, l, top, bottom = edges(perp, spot, i)
    k = cooldown(i, e)
    block = np.searchsorted(CUT, times, side="right")-1
    grid = pd.DataFrame(dict(block=block, grid=1, complete=valid, raw=e != 0,
                             kept=np.isin(times, times[k]))).groupby("block").sum()
    i, h, l, top, bottom = i[k], h[k], l[k], top[k], bottom[k]
    p = perp[i-1, 3]
    x = np.column_stack([10000*np.minimum(h-p, p-l)/p, 10000*(h-l)/p,
                         10000*(top-bottom)/p, (2*p-top-bottom)/np.maximum(1, top-bottom),
                         *features(perp, i), *features(spot, i)]).round(6)
    check(np.isfinite(x).all(), "nonfinite feature")
    q = pd.DataFrame(dict(t=times[k], block=block[k], H=h, L=l, e=e[k]))
    q[list(FEATURES)] = x
    return q, grid.reset_index()


def observe(q, d, tape, market):
    """One row per decision. Last bar in the pre-arrival path ends at the receipt minute."""
    start = (q.t.to_numpy()-CUT[0])//M
    a, b = start+d, start+d+30
    price, ms, bad = market
    # Tape includes one prior close. Offset zero is a valid decision.
    check(len(tape) == len(price)+1, "one prior bar required")
    check(d in (2, 5) and start.min() >= 0 and b.max() < len(tape), "receipt range")
    x, y = price[a], price[b]
    p = tape[start, 3]
    tape = tape[1:]
    pre = start[:, None]+np.arange(d)
    hi = np.maximum(tape[pre, 1].max(axis=1), x)
    lo = np.minimum(tape[pre, 2].min(axis=1), x)
    ok = (x > 0) & ~bad[pre].any(axis=1)
    fresh = ok & ((hi-p)*500 < p) & ((p-lo)*500 < p)
    inside = ok & (hi < q.H.to_numpy()) & (lo > q.L.to_numpy())
    ready = fresh & inside
    bars = a[:, None]+np.arange(30)
    up = (tape[bars, 1]-x[:, None])*500 >= x[:, None]
    down = (x[:, None]-tape[bars, 2])*500 >= x[:, None]
    crossing = up | down
    k = crossing.argmax(axis=1)
    j = np.arange(len(k))
    seen = crossing.any(axis=1)
    clean = (x > 0) & ~bad[bars].any(axis=1)
    first = np.where(~clean, -2, np.where(seen, k, -1))
    lead = (first > 5) | ((first == 5) & (ms[a+5] >= ms[a]))
    touch = np.where(first >= 0, up[j, k].astype(int)-down[j, k].astype(int), 0)
    actual = np.where((x > 0) & (y > 0), np.sign(y-x), 0)
    # strict_side and usable_side are signed outcomes, 0 for neither direction.
    strict_side = np.where(fresh & (touch == actual) & lead, actual, 0)
    return pd.DataFrame(dict(t=q.t.to_numpy(), lag=d, entry=x, exit=y, entry_ms=ms[a],
                             exit_ms=ms[b], fresh=fresh.astype(int), inside=inside.astype(int),
                             ready=ready.astype(int), first=first, touch=touch, actual=actual,
                             strict_side=strict_side, usable_side=strict_side*inside))
