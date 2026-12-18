"""Full-position exit activated by a completed close two risk units in profit."""
import numpy as np


def _risk(high, low, close, i, scale):
    previous = close[i-14:i]
    upper = np.maximum(high[i-13:i+1], previous)
    lower = np.minimum(low[i-13:i+1], previous)
    total = round(float((upper-lower).sum()) * scale)
    signal = round(float(close[i]) * scale)
    # Round up both twice the 14-bar mean true range and the 30 bp floor.
    return max((total+6)//7, (3*signal+999)//1000)


def _breakeven(entry, side):
    numerator = entry * (10000+2*side) * (10000+5*side)
    denominator = (10000-2*side) * (10000-5*side)
    return (numerator + (denominator-1 if side == 1 else 0)) // denominator


def simulate(bars, i, start, side, regime, tick):
    """Return one full exit and the sequence of stop changes effective at each j."""
    if side not in (-1, 1) or tick not in (.01, .1):
        raise ValueError("invalid side or tick")
    if regime not in ("trend", "range", "expansion"):
        raise ValueError("invalid regime")
    end = i + 48
    if i < 14 or not i+2 <= start <= i+15 or end >= len(bars):
        raise ValueError("invalid window")

    o, h, l, c, v = (bars[k].to_numpy(copy=False) for k in "ohlcv")
    if not v[start] > 0:
        raise ValueError("untradable_entry")
    scale = round(1 / tick)
    distance = _risk(h, l, c, i, scale)
    entry = round(float(o[start])*scale)
    # Use signed ticks so improvement is always positive.
    best = side*entry
    stop = best-distance
    activation = best+2*distance
    floor = side*_breakeven(entry, side)
    adverse = l if side == 1 else h
    reason = "initial"
    moves = []
    result = dict(initial=side*stop/scale, target=side*activation/scale,
                  distance=distance/scale, be=side*floor/scale,
                  ambiguous=False, moves=moves)

    def exit_at(j, price, reason, at):
        leg = dict(j=int(j), price=side*price/scale, weight=1., reason=reason, at=at)
        return dict(**result, legs=[leg])

    for j in range(start, end+1):
        if not v[j] > 0:
            continue
        opened = side*round(float(o[j])*scale)
        if opened <= stop:
            return exit_at(j, opened, reason, "open")
        if side*round(float(adverse[j])*scale) <= stop:
            return exit_at(j, stop, reason, "intrabar")

        close = side*round(float(c[j])*scale)
        if j == end:
            return exit_at(j, close, "expiry", "close")
        best = max(best, close)
        if best >= activation:
            new = max(best-distance, floor)
            if new > stop:
                stop = new
                reason = "breakeven" if stop == floor else "trail"
                moves.append(dict(j=int(j+1), stop=side*stop/scale))
    raise ValueError("untradable_expiry")
