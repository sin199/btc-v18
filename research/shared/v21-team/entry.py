"""Causal first-confirmation rule for the V21 four-hour decision clock."""
from math import isfinite
from operator import index

import numpy as np

STEP = 300_000
WAIT = 12
LOOKBACK = {"trend": 24, "expansion": 336, "range": 3}


def confirm(bars, i, side, regime):
    """Return (first qualifying completed bar or None, reason). No fills here."""
    i = index(i)
    if side not in (-1, 1) or regime not in LOOKBACK or not 0 <= i < len(bars):
        raise ValueError("Expected a valid signal row, nonzero side and active regime")
    start = i + 1 - LOOKBACK[regime]
    if start < 0:
        return None, "warmup"

    # Pull column views once. Only inspect the reference slice and completed
    # confirmation rows through the first decisive event.
    t, o, h, l, c, v = (bars[k].to_numpy(copy=False) for k in ("t", "o", "h", "l", "c", "v"))
    ref = slice(start, i + 1)
    if not (np.all(np.diff(t[ref]) == STEP)
            and all(np.isfinite(a[ref]).all() for a in (o, h, l, c, v))
            and np.all((l[ref] > 0) & (v[ref] >= 0)
                       & (l[ref] <= np.minimum(o[ref], c[ref]))
                       & (np.maximum(o[ref], c[ref]) <= h[ref]))):
        return None, "bad_data"

    # Reflect shorts into long coordinates.
    high, low = (h, l) if side == 1 else (l, h)
    def ceiling(begin, end):
        return high[begin:end].max() if side == 1 else -high[begin:end].min()

    anchor = side * c[i]
    if regime == "range":
        cap = ceiling(i - 2, i + 1)
        floor = low[i-2:i+1].min() if side == 1 else -low[i-2:i+1].max()
    else:
        cap = ceiling(i - 23, i + 1)
        if regime == "expansion":
            prior = ceiling(i - 335, i - 47)

    prev = None
    for j in range(i + 1, min(i + 1 + WAIT, len(bars))):
        if not (t[j] - t[j-1] == STEP and isfinite(v[j]) and v[j] >= 0
                and isfinite(h[j]) and 0 < l[j] <= o[j] <= h[j] and l[j] <= c[j] <= h[j]):
            return None, "bad_data"
        if v[j] == 0:
            prev = None
            continue
        close = side * c[j]
        advances = close > side * o[j]
        if regime == "range":
            if advances and side * low[j] < floor < close:
                return j, "reclaim"
            if advances and close > cap:
                return j, "reversal"
            continue
        if regime == "expansion" and close <= prior:
            return None, "failed_expansion"
        if prev is not None:
            if min(prev, close) > cap:
                return j, "breakout"
            if advances and prev < anchor < close:
                return j, "retest"
        prev = close

    return None, "timeout" if i + WAIT < len(bars) else "pending"
