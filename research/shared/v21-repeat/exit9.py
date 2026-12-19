"""Five frozen eight-hour executions with one decision after the fourth hour."""
from math import isfinite, nan
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v21-consensus"))
from settle6 import _after_cost

EPS = 1e-8


def _checkpoint(closed, side, atr):
    """Only rows 1 through 47, starting with the actual entry bar."""
    if not (closed[0,4] > 0 and closed[-1,4] > 0):
        return False, False
    entry = float(closed[0,0])
    gain = side*(float(closed[-1,3])-entry)
    closes = closed[closed[:,4]>0, 3]
    best = float(closes.max() if side==1 else closes.min())
    peak = side*(best-entry)
    return gain <= -atr+EPS, peak >= atr-EPS and gain <= peak/2+EPS


def _payment(slot, side, entry):
    if slot is None:
        return nan
    rate, mark, source = slot
    if (source == "missing" or rate is None or mark is None or
            not isfinite(rate) or not isfinite(mark) or mark <= 0):
        return nan
    return -side*10000*rate*mark/entry


def _account(path, side, due_i, slot, entry_i, reason):
    # The last bar closes at boundary 96. The early exit is an open at 49.
    expiry = reason == "expiry"
    j = 95 if expiry else 49
    x = float(path[entry_i,0])
    y = float(path[j,3 if expiry else 0])
    row = dict(entry_i=entry_i, exit_i=j, reason=reason)
    if not all(isfinite(v) and v>0 for v in (path[entry_i,4],path[j,4],x,y)):
        return dict(**row, status="missing", entry=nan, exit=nan, gross=nan,
                    net=nan, funding=nan, funded=nan, stress_funded=nan)
    funding = _payment(slot,side,x) if due_i <= (96 if expiry else j) else 0.
    net = _after_cost(x,y,side,5,2)
    return dict(**row, status="fill", entry=x, exit=y, gross=side*10000*(y/x-1),
                net=net, funding=funding, funded=net+funding,
                stress_funded=_after_cost(x,y,side,10,5)+funding)


def evaluate(path, side, atr, due_i, slot):
    """Evaluate a fixed array of 96 five-minute OHLCV rows, beginning at T."""
    if path.shape != (96,5) or side not in (-1,1) or due_i not in (48,96):
        raise ValueError("Invalid path, direction or settlement clock")
    if not isfinite(atr) or atr < 0:
        raise ValueError("Invalid hourly ATR")
    side = int(side)
    fail, protect = _checkpoint(path[1:48],side,float(atr))
    reasons = dict(base="expiry", delay="expiry",
                   fail="fail" if fail else "expiry",
                   protect="protect" if protect else "expiry",
                   both="fail" if fail else "protect" if protect else "expiry")
    return {name:_account(path,side,due_i,slot,2 if name=="delay" else 1,reason)
            for name,reason in reasons.items()}
