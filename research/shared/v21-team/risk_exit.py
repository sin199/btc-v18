"""V21 four-hour exits. Trigger comparisons and line updates use integer ticks."""
import numpy as np


def _breakeven(entry, side):
    """Reference fee and adverse slippage of 5 and 2 bp per leg."""
    num = entry * (10000 + 2 * side) * (10000 + 5 * side)
    den = (10000 - 2 * side) * (10000 - 5 * side)
    return (num + (den - 1 if side == 1 else 0)) // den


def simulate(bars, i, start, side, regime, tick):
    """Use only the signal history and the actual holding window, through T+4h."""
    if side not in (-1, 1) or tick not in (0.01, 0.1):
        raise ValueError("invalid side or tick")
    if regime not in ("trend", "range", "expansion"):
        raise ValueError("invalid regime")
    end = i + 48
    if i < 14 or not i + 2 <= start <= i + 15 or end >= len(bars):
        raise ValueError("invalid window")
    scale = round(1 / tick)
    o, h, l, c, v = (bars[key].to_numpy(copy=False) for key in "ohlcv")
    if not v[start] > 0:
        raise ValueError("untradable_entry")
    # Fourteen true ranges, including the signal bar. No entry-bar extrema.
    prev = c[i-14:i]
    hi = np.maximum(h[i-13:i+1], prev)
    lo = np.minimum(l[i-13:i+1], prev)
    total = round(float((hi-lo).sum()) * scale)
    signal = round(float(c[i]) * scale)
    distance = max((total + 6)//7, (3*signal + 999)//1000)
    entry = round(float(o[start]) * scale)
    # Signed prices increase with profit on both sides.
    stop = side*entry - distance
    target = side*entry + distance
    floor = side*_breakeven(entry, side)
    best = side*entry
    legs, moves = [], []
    result = dict(initial=side*stop/scale, target=side*target/scale,
                  distance=distance/scale, be=side*floor/scale,
                  legs=legs, moves=moves, ambiguous=False)

    def record(q, weight, reason, at):
        legs.append(dict(j=int(j), price=side*q/scale, weight=weight,
                         reason=reason, at=at))

    weight = 1.
    reason = "initial"
    for j in range(start, end+1):
        if not v[j] > 0:
            continue
        opened = side*round(float(o[j])*scale)
        if opened <= stop:
            record(opened, weight, reason, "open")
            return result
        if weight == 1 and opened >= target:
            record(target, .5, "target", "open")
            weight = .5

        adverse, favorable = (l[j], h[j]) if side == 1 else (h[j], l[j])
        hit = side*round(float(adverse)*scale) <= stop
        take = weight == 1 and side*round(float(favorable)*scale) >= target
        if hit:
            result["ambiguous"] = bool(take)
            record(stop, weight, reason, "intrabar")
            return result
        if take:
            record(target, .5, "target", "intrabar")
            weight = .5
        close = side*round(float(c[j])*scale)
        if j == end:
            record(close, weight, "expiry", "close")
            return result
        best = max(best, close)
        if weight == .5:
            new = max(floor, best-distance, stop)
            if new > stop:
                stop = new
                reason = "breakeven" if stop == floor else "trail"
                moves.append(dict(j=int(j+1), stop=side*stop/scale))
    raise ValueError("untradable_expiry")
