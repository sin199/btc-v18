"""Small OHLC-only context reader. Never predicts a side or changes an alert."""
from math import isfinite

STEP = 300_000


def observe(closed, asof_ms):
    """Last 49 contiguous UTC [open_ms, open, high, low, close, ...] rows."""
    rows = closed[-49:]
    if len(rows) != 49:
        raise ValueError("need 49 completed 5m candles")
    start = rows[0][0]
    if start % STEP or not isfinite(asof_ms) or not start+49*STEP <= asof_ms < start+50*STEP:
        raise ValueError("unclosed or stale data")
    for i, r in enumerate(rows):
        t, o, h, low, c = r[:5]
        if t != start+i*STEP or not all(isfinite(v) for v in (o, h, low, c)):
            raise ValueError("missing or invalid data")
        if not 0 < low <= min(o, c) <= max(o, c) <= h:
            raise ValueError("invalid OHLC")
    hi = max(r[2] for r in rows[:-1])
    lo = min(r[3] for r in rows[:-1])
    t, _, h, low, c = rows[-1][:5]
    up, dn = h > hi, low < lo
    side = int(up)-int(dn)
    edge = hi if side == 1 else lo if side == -1 else None
    if side == 0:
        state = "both" if up else "inside"
    else:
        state = "outside" if side*(c-edge) > 0 else "wick"
    return dict(at_ms=int(t)+STEP, high=float(hi), low=float(lo),
                edge=float(edge) if side else None, crossed_side=side, state=state)


def reaction(first, next_close_ms, next_close):
    """Resolve only the immediately following closed bar, on the original edge."""
    if next_close_ms != first["at_ms"]+STEP or not isfinite(next_close) or next_close <= 0:
        raise ValueError("expected next completed candle")
    if first["state"] in ("inside", "both"):
        return "unclassified"
    outside = first["crossed_side"]*(next_close-first["edge"]) > 0
    if first["state"] == "wick":
        return "rebreak" if outside else "inside_again"
    return "held" if outside else "failed"
