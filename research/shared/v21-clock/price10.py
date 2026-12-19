"""V21 fixed-direction executions on five-minute BTC perpetual paths."""
from math import isfinite, nan
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v21-consensus"))
from settle6 import _after_cost

EPS = 1e-8
# Entry open, exit row, exit column (0 open / 3 close).
CLOCKS = {"early": (1,95,3), "wait": (49,95,3), "late": (49,143,3),
          "delay": (50,143,3), "cut": (1,49,0)}


def profitable_peak(path, side, atr):
    """Check only completed, traded closes from the first entry to T+4h."""
    if path.ndim != 2 or path.shape[1] != 5 or len(path) < 48:
        raise ValueError("Need a complete four-hour OHLCV prefix")
    if side not in (-1,1) or not isfinite(atr) or atr < 0:
        raise ValueError("Invalid direction or ATR")
    entry = float(path[1,0])
    if not all(isfinite(x) and x>0 for x in (entry,path[1,4])):
        return False
    closes, volume = path[1:48,3], path[1:48,4]
    valid = np.isfinite(volume) & (volume>0) & np.isfinite(closes) & (closes>0)
    return bool(np.any(side*(closes[valid]-entry) >= atr-EPS))


def _funding(slot, side, entry):
    if slot is None:
        return nan
    rate, mark, source = slot
    if (source == "missing" or rate is None or mark is None or
            not isfinite(rate) or not isfinite(mark) or mark<=0):
        return nan
    return -side*10000*rate*mark/entry


def _quote(path, side, slot, start, end, column):
    entry = float(path[start,0])
    exit_price = float(path[end,column])
    row = dict(entry_i=start, exit_i=end)
    if not all(isfinite(x) and x>0 for x in (entry,exit_price,path[start,4],path[end,4])):
        return dict(**row, status="missing", entry=nan, exit=nan, gross=nan, net=nan,
                    funding=nan, funded=nan, stress_funded=nan)
    # The T+8h settlement is included even when the exit is that exact close.
    funding = _funding(slot,side,entry) if end+int(column==3)>=96 else 0.
    net = _after_cost(entry,exit_price,side,5,2)
    stress = _after_cost(entry,exit_price,side,10,5)
    return dict(**row, status="fill", entry=entry, exit=exit_price,
                gross=side*10000*(exit_price/entry-1), net=net, funding=funding,
                funded=net+funding, stress_funded=stress+funding)


def prices(path, side, slot, atr):
    """Price every fixed clock independently, without screening on the observed peak."""
    if path.shape != (144,5) or side not in (-1,1):
        raise ValueError("Expected 144 five-minute OHLCV rows and a signed direction")
    if not isfinite(atr) or atr < 0:
        raise ValueError("Invalid hourly ATR")
    return {name:_quote(path,int(side),slot,*clock) for name,clock in CLOCKS.items()}
