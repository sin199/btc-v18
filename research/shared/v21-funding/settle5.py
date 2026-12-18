"""Value one UTC-day position on closed five-minute BTC perpetual data."""
from math import isfinite, nan
from operator import index

MINUTE = 60_000
STEP = 5*MINUTE
HOUR = 60*MINUTE
DAY = 24*HOUR


def _quote(bars, ms, field):
    times = bars.t.to_numpy(copy=False)
    j = times.searchsorted(ms)
    if j == len(times) or times[j] != ms:
        return nan
    volume = float(bars.v.iat[j])
    quote = float(bars[field].iat[j])
    if not (isfinite(volume) and volume > 0 and isfinite(quote) and quote > 0):
        return nan
    return quote


def _after_cost(entry, exit_price, side, fee, slip):
    # Same notional and per-fill charges as v21-team/replay.py.
    x = entry*(1+side*slip/10000)
    y = exit_price*(1-side*slip/10000)
    return (side*10000*(y-x)-fee*(x+y))/entry


def price(bars, slots, t, side, delay=5):
    """Keep price returns when any one of the three funding observations is absent."""
    t = index(t)
    if t % DAY or side not in (-1, 1) or delay not in (5, 10):
        raise ValueError("Expected midnight UTC, a signed direction, and 5 or 10 minutes")
    begin, end = t+int(delay)*MINUTE, t+DAY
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
    for hours in (8, 16, 24):
        rate, mark, source = slots.get(t+hours*HOUR, (nan, nan, "missing"))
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
