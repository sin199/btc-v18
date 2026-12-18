"""Audit V21 exits independently of the execution engines and the return ledger."""
from collections import defaultdict
from math import isclose

import numpy as np
import pandas as pd

from leg_check import _fee_floor, check_path

STEP = 300_000
RUN = {"Early", "GateRun", "Delay", "Late"}


def _full(r, scale, prices, volume):
    """Build all effective stops from lagged running closes, then find the first hit."""
    i, start, side = r.i, int(r.start), int(r.side)
    end = i + 48
    o, h, l, c = prices
    history = slice(i-13, i+1)
    prev = c[i-14:i]
    tr = np.maximum.reduce([h[history]-l[history], abs(h[history]-prev), abs(l[history]-prev)])
    distance = max(-(-int(tr.sum())//7), -(-3*int(c[i])//1000))
    x = int(o[start])
    initial = x - side*distance
    if r.status == "fill":
        assert r.initial == initial/scale and r.distance == distance/scale
    active = np.full(end-start+1, initial, dtype=np.int64)
    valid = volume[start:end+1] > 0
    long = side == 1
    if r.model in RUN:
        target = x + side*2*distance
        be = _fee_floor(x, side)
        if r.status == "fill":
            assert r.target == target/scale and r.be == be/scale and r.ambiguous == False
        # For each opening use only earlier traded closes. Stop changes after the
        # first hit will be discarded, even if a later close makes a new high.
        closes = np.where(valid[:-1], c[start:end], x)
        better = np.maximum if long else np.minimum
        best = better.accumulate(closes)
        activated = best >= target if long else best <= target
        active[1:] = np.where(activated, better(best-side*distance, be), initial)
    else:
        assert r.model == "Stop" and pd.isna(r.target) and pd.isna(r.be)
        be = None

    adverse = (l if long else h)[start:end+1]
    hit = np.flatnonzero(valid & ((adverse <= active) if long else (adverse >= active)))
    last = int(hit[0]) if len(hit) else end-start
    j = start + last
    changed = np.flatnonzero(np.diff(active[:last+1])) + 1
    moves = [dict(j=int(start+k), stop=active[k]/scale) for k in changed]
    if r.status == "missing":
        assert r.reason == "untradable_expiry" and not len(hit) and not valid[-1]
        return [], moves
    if len(hit):
        stop = active[last]
        gap = o[j] <= stop if long else o[j] >= stop
        price = o[j] if gap else stop
        reason = "initial" if stop == initial else "breakeven" if stop == be else "trail"
        at = "open" if gap else "intrabar"
    else:
        assert valid[-1]
        price, reason, at = c[j], "expiry", "close"
    leg = dict(j=j, price=price/scale, weight=1., reason=reason, at=at)
    return [leg], moves


def check(bars, trades, legs, moves):
    """Check every filled row and reject absent, duplicate or orphaned path records."""
    if not __debug__:
        raise RuntimeError("Enable assertions to audit exit paths")
    def key(a):
        return a.venue, a.t, a.i, a.model

    parts, changes = defaultdict(list), defaultdict(list)
    for a in legs.itertuples():
        parts[key(a)].append(a)
    for a in moves.itertuples():
        changes[key(a)].append(dict(j=a.j, stop=a.stop))
    time, volume = (bars[k].to_numpy(copy=False) for k in ("t", "v"))
    # Use integer cents for the early BTCUSDT archive and tenths thereafter.
    grids = {}
    for r in trades.itertuples():
        k = key(r)
        assert r.status == "fill" and r.side in (-1, 1) and k in parts, k
        split, updates = parts.pop(k), changes.pop(k, [])
        actual = [dict(j=a.j, price=a.price, weight=a.weight, reason=a.reason, at=a.at)
                  for a in split]
        scale = 100 if r.venue == "bn" and r.t < 1651363200000 else 10
        if r.model in ("Team", "Half"):
            path = dict(initial=r.initial, distance=r.distance, target=r.target, be=r.be,
                        ambiguous=r.ambiguous, legs=actual, moves=updates)
            check_path(bars, r.i, int(r.start), r.side, r.regime, 1/scale, path)
        elif r.model == "Hold":
            end = r.i+48
            expected = dict(j=end, price=bars.c.iat[end], weight=1., reason="expiry", at="close")
            assert actual == [expected] and not updates, k
            assert all(pd.isna(p) for p in (r.initial, r.target, r.distance, r.be)), k
        else:
            if scale not in grids:
                grids[scale] = [np.rint(bars[col].to_numpy()*scale).astype(np.int64)
                                for col in "ohlc"]
            expected, track = _full(r, scale, grids[scale], volume)
            assert actual == expected and updates == track, (k, actual, expected, updates, track)

        assert r.moves == len(updates) and r.half == (len(split)==2), k
        assert r.reason == split[-1].reason and r.exit_end_ms == split[-1].exit_end_ms, k
        assert isclose(r.avg_exit, sum(a.weight*a.price for a in split), abs_tol=1e-8, rel_tol=0), k
        for n, a in enumerate(split, 1):
            assert a.leg == n and volume[a.j] > 0, k
            assert a.exit_ms == time[a.j] + STEP*(a.at=="close"), k
            assert a.exit_end_ms == a.exit_ms + (STEP-1)*(a.at=="intrabar"), k
            assert r.entry_ms <= a.exit_ms <= a.exit_end_ms <= r.t+48*STEP, k
    assert not parts and not changes, "Unmatched legs or stop changes"
