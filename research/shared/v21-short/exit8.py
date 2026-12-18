"""Close-only BTC exits, with one complete five-minute bar for processing."""
from math import isfinite

EPS = 1e-8
EXPIRY = (-1, 95, "expiry")


def exits(path, side, atr, low4, high4):
    """Return (trigger row, execution row, reason) independently for each rule."""
    if path.shape != (96, 5) or side not in (-1, 1):
        raise ValueError("Expected 96 five-minute OHLCV rows and side +1 or -1")
    if not all(map(isfinite, (atr, low4, high4))) or atr < 0 or low4 > high4:
        raise ValueError("Invalid signal-time ATR or four-hour range")

    # In signed coordinates an adverse break always crosses a lower boundary.
    side = int(side)
    limit = side*float(low4 if side == 1 else high4)
    activate = side*float(path[1, 0]) + float(atr)
    adverse = path[:, 2 if side == 1 else 1]
    armed = False
    consecutive = 0
    invalid = reversal = EXPIRY

    # A close at j is known at open j+1. Execute at j+2, regardless of the
    # future opening's liquidity. The settlement ledger validates that fill.
    for j in range(1, 94):
        if not path[j, 4] > 0:
            consecutive = 0
            continue
        close = side*float(path[j, 3])
        if invalid == EXPIRY and close < limit-EPS:
            invalid = (j, j+2, "invalid")
        if reversal == EXPIRY and armed and consecutive >= 3:
            prior = min(side*float(x) for x in adverse[j-3:j])
            if close < prior-EPS:
                reversal = (j, j+2, "reversal")
        if invalid != EXPIRY and reversal != EXPIRY:
            break
        # A qualifying close can only arm later bars, never itself.
        armed = armed or close >= activate-EPS
        consecutive += 1

    both = invalid
    if invalid == EXPIRY or (reversal != EXPIRY and reversal[0] < invalid[0]):
        both = reversal
    return {"invalid": invalid, "reversal": reversal, "both": both}
