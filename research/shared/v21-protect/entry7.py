"""Closed five-minute follow-through and independent execution quotes for V21."""
from math import isfinite
from operator import index

STEP = 300_000


def entry_check(bars, t, side):
    """Diagnose one signal at T. The follow decision uses only closes through T+5."""
    t = index(t)
    if side not in (-1, 1) or t % STEP or len(bars) < 4:
        raise ValueError("Expected a five-minute boundary, a side and four bars")
    i = (t - int(bars.t.iat[0])) // STEP
    if not 1 <= i < len(bars)-2:
        raise ValueError("Incomplete entry window")
    if any(bars.t.iat[i+k] != t+k*STEP for k in (-1, 0, 1, 2)):
        raise ValueError("Misaligned entry window")

    close0, close5 = float(bars.c.iat[i-1]), float(bars.c.iat[i])
    ok = all(0 < bars.v.iat[j] < float("inf") for j in (i-1, i))
    if ok and not (0 < close0 and 0 < close5 and isfinite(close0) and isfinite(close5)):
        raise ValueError("Invalid completed close")
    delta = float(side)*(close5-close0) if ok else 0.
    follow = delta > 0
    move = 10000*delta/close0 if ok else 0.

    # The later opening prices never determine the confirmation flag.
    def quote(j):
        price = float(bars.o.iat[j])
        if not (0 < bars.v.iat[j] < float("inf") and 0 < price and isfinite(price)):
            raise ValueError("untradable_entry")
        return price

    return dict(follow=follow, move_bp=move, entry5=quote(i+1), entry10=quote(i+2),
                close0=close0, confirmation_ok=ok)
