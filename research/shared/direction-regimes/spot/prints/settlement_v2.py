"""Exact boundary repair for RG06. Keep the earlier unsuccessful runner and all locks intact."""
import numpy as np
from spot.build import minute_sources
from spot.source import require
from spot.prints.collect import windows
from spot.prints.source import SPAN, stamps
from spot.prints.quote import quotes, match_old, match_spot, SETTLE


def combine(stamps_ms, monthly):
    settlements = (stamps_ms//SETTLE+1)*SETTLE
    event = settlements-stamps_ms == 1_800_000
    needed = np.unique(settlements[event])
    price, rate = {}, {}
    for month, values in monthly:
        for x, delta, target in [(values['fee'], 0, rate), (values['mark'], -60000, price)]:
            for t in needed:
                key = t+delta
                if x[0, 0] <= key <= x[-1, 0]:
                    j = np.searchsorted(x[:, 0], key)
                    require(x[j, 0] == key and np.isfinite(x[j, 1]) and t not in target, (month, t))
                    target[t] = x[j, 1]
    require(set(rate) == set(price) == set(needed), 'unpaired rate or previous mark')
    return event, np.array([price[k]*rate[k] if flag else 0. for k, flag in zip(settlements, event)])


def calculate(cache, manifest, inputs, agg_folder, daily, minute):
    t, x = windows(cache, manifest, 'perp', SPAN)
    require(t == stamps() == inputs.t.tolist(), 'original and registered clocks disagree')
    t = np.asarray(t)
    event, charge = combine(t, minute_sources(minute, ['mark', 'fee']))
    frame = quotes(t, x, inputs.previous.values, event, charge)
    sec, shifts = match_old(t, x, frame, agg_folder)
    cash = match_spot(cache, manifest, daily)
    return dict(quote=frame, compare_seconds=sec, compare_quotes=shifts, spot_check=cash)
