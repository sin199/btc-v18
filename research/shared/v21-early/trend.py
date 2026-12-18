"""Frozen four-hour trend and expansion filter at the decision close."""
from decimal import Decimal
from operator import index

import numpy as np


def select(bars, i, side, regime):
    """Keep a favorable close inside the previous three-hour range."""
    i = index(i)
    if not 0 <= i < len(bars) or side not in (-1, 1) or regime not in ("trend", "expansion"):
        raise ValueError("Expected a valid row, a nonzero side and trend or expansion")
    if i < 47:
        return False, "warmup"

    window = slice(i-47, i+1)
    t, o, h, l, c, v = (bars[k].to_numpy(copy=False)[window] for k in ("t", "o", "h", "l", "c", "v"))
    if not (np.all(np.diff(t)==300_000) and np.isfinite([o,h,l,c,v]).all()
            and np.all((v>0) & (l>0) & (l<=np.minimum(o,c)) & (np.maximum(o,c)<=h))):
        return False, "bad_data"

    close = c[-1]
    if (close<=o[0] if side==1 else close>=o[0]):
        return False, "no_progress"
    high, low = h[:36].max(), l[:36].min()
    # Decimal prices keep exact midpoint ties on the rejection side.
    twice = 2*Decimal(str(close))
    total = Decimal(str(high))+Decimal(str(low))
    if (twice<=total if side==1 else twice>=total):
        return False, "weak_close"
    if (close>=high if side==1 else close<=low):
        return False, "extended"
    return True, "pass"
