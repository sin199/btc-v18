"""First-hour pullback and breakout confirmations, independent of future fills."""
from math import isfinite

TOL = 1e-8
NONE = (-1, -1)


def entries(path, side, close0, atr, low4, high4):
    """Map each rule to (confirmation bar, scheduled opening bar) relative to T."""
    if side not in (-1, 1) or path.ndim != 2 or path.shape[1] != 5:
        raise ValueError("Expected a nonzero side and a five-column OHLCV path")
    if not all(map(isfinite, (close0, atr, low4, high4))) or atr < 0 or low4 > high4:
        raise ValueError("Invalid reference levels")
    anchor = side * float(close0)
    pull_level = anchor - .5 * atr
    edge = side * float(high4 if side == 1 else low4)
    armed = False
    pull = breakout = NONE
    for j, (_, _, _, close, volume) in enumerate(path[:12]):
        if not (0 < volume and isfinite(volume) and isfinite(close)):
            continue
        price = side * float(close)
        # Check the state entering this bar before arming on this close.
        if armed and price >= anchor - TOL and pull == NONE:
            pull = (j, j+2)
        if price <= pull_level + TOL:
            armed = True
        if price > edge + TOL and breakout == NONE:
            breakout = (j, j+2)
        if pull != NONE and breakout != NONE:
            break
    return {"pull": pull, "break": breakout}
