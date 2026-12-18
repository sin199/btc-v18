"""Settle a fixed 8 h or 24 h holding window after the decision is frozen."""
from math import isfinite, nan
from operator import index
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v21-funding"))
from settle5 import HOUR, MINUTE, STEP, _after_cost, _quote


def price(bars, slots, t, side, hours, delay=5):
    """Use an exact delayed open and the final close, with funding in (entry, exit]."""
    t = index(t)
    if hours not in (8, 24) or t % (int(hours)*HOUR):
        raise ValueError("Expected an aligned UTC signal for an 8 or 24 hour window")
    if side not in (-1, 1) or delay not in (5, 10):
        raise ValueError("Expected a signed direction and 5 or 10 minutes")
    begin = t + int(delay)*MINUTE
    end = t + int(hours)*HOUR
    entry = _quote(bars, begin, "o")
    exit_price = _quote(bars, end-STEP, "c")
    if not isfinite(entry) or not isfinite(exit_price):
        reason = "untradable_entry" if not isfinite(entry) else "untradable_expiry"
        return dict(status="missing", reason=reason, entry_ms=begin, exit_ms=end,
                    entry=nan, exit=nan, gross=nan, net=nan, funding=nan, funded=nan,
                    stress=nan, stress_funded=nan, approx_count=0, missing_count=0)

    net = _after_cost(entry, exit_price, side, 5, 2)
    stress = _after_cost(entry, exit_price, side, 10, 5)
    funding = 0.
    approx = missing = 0
    for due in range(t+8*HOUR, end+1, 8*HOUR):
        rate, mark, source = slots.get(due, (nan, nan, "missing"))
        if (source == "missing" or rate is None or mark is None or
                not isfinite(rate) or not isfinite(mark) or mark <= 0):
            missing += 1
            continue
        approx += int(source in ("mark_close", "perp_close"))
        funding -= side*10000*rate*mark/entry
    if missing:
        funding = nan
    return dict(status="fill", reason="expiry", entry_ms=begin, exit_ms=end,
                entry=entry, exit=exit_price, gross=10000*side*(exit_price/entry-1),
                net=net, funding=funding, funded=net+funding, stress=stress,
                stress_funded=stress+funding, approx_count=approx, missing_count=missing)
