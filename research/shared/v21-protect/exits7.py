"""Causal five-minute exit paths. All prices are raw, before costs."""
from math import isfinite

EPS = 1e-8


def fills(path, side, dist, mode):
    """Return (row, fraction of original quantity, raw price, reason) in fill order."""
    if path.ndim != 2 or path.shape[1] != 5 or not len(path):
        raise ValueError("Expected a nonempty OHLCV path")
    if side not in (-1, 1) or mode not in ("hold", "stop", "lock", "trail", "half"):
        raise ValueError("Invalid side or mode")
    if not isfinite(dist) or dist < 0 or (mode != "hold" and dist == 0):
        raise ValueError("Invalid stop distance")
    if not path[0, 4] > 0 or not path[-1, 4] > 0:
        raise ValueError("Entry and expiry both require trades")

    last = len(path)-1
    if mode == "hold":
        return [(last, 1., float(path[last, 3]), "expiry")]

    # Reflect short prices so favorable movement always increases the price.
    side, dist = int(side), float(dist)
    entry = side*float(path[0, 0])
    stop = entry-dist
    trigger = entry+dist
    adverse = 2 if side == 1 else 1
    remaining = 1.
    half_at = None
    legs = []
    for j, bar in enumerate(path):
        if not bar[4] > 0:
            # A scheduled reduction is valid only on its specific opening.
            continue
        opened = side*float(bar[0])
        if opened < stop-EPS:
            legs.append((j, remaining, side*opened, "gap"))
            return legs
        if opened <= stop+EPS:
            legs.append((j, remaining, side*stop, "stop"))
            return legs
        if j == half_at:
            legs.append((j, .5, side*opened, "half"))
            remaining = .5
        if side*float(bar[adverse]) <= stop+EPS:
            legs.append((j, remaining, side*stop, "stop"))
            return legs

        close = side*float(bar[3])
        if j == last:
            legs.append((j, remaining, side*close, "expiry"))
            return legs
        if mode != "stop" and close >= trigger-EPS:
            # These changes can affect only subsequent bars. Taking the running
            # max of close-dist is equivalent to tracking the best close.
            stop = entry if mode == "lock" else max(stop, close-dist)
            if mode == "half" and half_at is None:
                half_at = j+1
    raise AssertionError("Expiry must have nonzero volume")
