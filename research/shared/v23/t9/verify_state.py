"""Independent streaming implementation of the T9 plan, for offline checks only."""
from collections import deque
from math import floor, isfinite

import numpy as np


def reference(b):
    """Active direction after each closed 5-minute candle; no future slices."""
    window = deque(maxlen=12)
    active = direction = 0
    pending = {}
    prev = None
    out = np.zeros(len(b), dtype=np.int8)
    for k, (t, op, hi, lo, c, qty) in enumerate(
            b[['t','open','high','low','close','volume']].itertuples(index=False, name=None)):
        valid = (all(map(isfinite, (t,op,hi,lo,c,qty))) and qty>0 and t%300000==0
                 and 0 < lo <= min(op,c) <= max(op,c) <= hi)
        if not valid or (prev is not None and t-prev != 300000):
            window.clear()
            pending.clear()
            active = direction = 0
        prev = t if valid else None
        if not valid:
            continue
        # Price comparisons can include exact halves and thirds, so use integers.
        px = round(c * 1_000_000)
        window.append((px, (hi-lo)/c))
        if len(window)<12:
            continue

        if active and (k >= active or direction*px <= stop):
            active = direction = 0

        # Keep at most six prior impulses. Each candidate is consumed on its
        # first confirmation even when superseded by a newer or held signal.
        hit = None
        for origin in tuple(pending):
            side, extent, terminal, first, max_retrace = pending.pop(origin)
            retrace = terminal - side*px
            if retrace >= extent:
                continue
            if first is None:
                if retrace < 0:
                    continue
                if 3*retrace < extent:
                    if k < origin+3:
                        pending[origin] = side,extent,terminal,None,0
                    continue
                first = k
            elif 2*retrace <= max_retrace:
                # Dict iteration from oldest to newest gives last hit priority.
                hit = side, terminal - max_retrace
                continue
            if k < first+3:
                pending[origin] = side,extent,terminal,first,max(max_retrace,retrace)

        if hit is not None and direction != hit[0]:
            direction, stop = hit
            active = k + 12
        out[k] = direction

        start = window[-7][0]
        side = (px>start) - (px<start)
        if not side:
            continue
        extent = abs(px-start)
        tenths = min(450,max(150,floor(sum(row[1] for row in window)*10000/12*10 + .5)))
        if extent*100_000 < start*(2*tenths):
            continue
        signed = [row[0]*side for row in list(window)[-7:]]
        if signed[-1]==max(signed) and sum(y>x for x,y in zip(signed,signed[1:]))>=5:
            pending[k] = side, extent, side*px, None, 0
    return out
