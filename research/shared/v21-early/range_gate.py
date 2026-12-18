"""An as-of-T filter for previously qualified V21 range candidates."""
from math import isclose
from operator import index

import numpy as np

DAY = 288
STEP = 300_000
ROOM_BP = 60


def _at_least(x, y):
    # Weighted sums and decimal quotes can differ by a few ulps at equality.
    return x >= y or isclose(x, y, rel_tol=1e-12)


def select(bars, i, side, regime):
    """Return (keep, reason) using only the 24 hours ending at row i."""
    i = index(i)
    if not 0 <= i < len(bars) or side not in (-1, 1) or regime != "range":
        raise ValueError("Expected a valid signal row and a qualified range side")
    if i+1 < DAY:
        return False, "warmup"

    window = slice(i+1-DAY, i+1)
    t, o, h, l, c, v = (bars[k].to_numpy(copy=False)[window] for k in "tohlcv")
    if not (np.all(np.diff(t) == STEP)
            and all(np.isfinite(a).all() for a in (o, h, l, c, v))
            and np.all((v >= 0) & (l > 0) & (l <= np.minimum(o, c))
                       & (np.maximum(o, c) <= h))):
        return False, "bad_data"
    if (v[-12:] == 0).any():
        return False, "no_volume"

    start, mid, last = o[-12], c[-4], c[-1]
    # Subtract the current close before aggregation to keep the distance signed.
    room = 10000 * side * np.dot(c-last, v) / (last*v.sum())
    if not _at_least(room, ROOM_BP):
        return False, "low_room"
    if side*(mid-start) >= 0:
        return False, "no_push"
    if side*(last-o[-3]) <= 0 or not _at_least(side*last, side*(start+mid)/2):
        return False, "no_recovery"
    return True, "pass"
