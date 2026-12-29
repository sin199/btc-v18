"""Enumerate calendars without future prices, labels, fitted models or test outcomes."""
from bisect import bisect_left, insort
from collections import deque
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import (M, DAY, START, END, PRIMARY, RECENT, AGES, check, verify, save,
                     perp, positions, old_calendar)


def count_bad(bad, k, n):
    prefix = np.r_[0, np.cumsum(bad, dtype=np.int64)]
    return prefix[k+1]-prefix[k+1-n]


def bitcoin(p, d):
    # d is an index in minutes after origin, equal to the first unavailable minute.
    k = d-1
    check(k.min() >= 60 and k.max() < len(p), "BTC range")
    valid = (count_bad(p[:, 4] <= 0, k, 61) == 0)
    hi = np.lib.stride_tricks.sliding_window_view(p[:, 1], 11)[k-10].max(axis=1)
    lo = np.lib.stride_tricks.sliding_window_view(p[:, 2], 11)[k-10].min(axis=1)
    return valid, (500*hi <= 501*lo)


def exposure(margin, d, age):
    k = d - age
    check(k.min() >= 60 and k.max() < len(margin), "margin range")
    valid = (count_bad((margin < 0).any(axis=1), k, 61) == 0)
    delta = margin[k] - margin[k-15]
    net = delta[:, 0] - delta[:, 1]
    return valid, np.where(valid, net, 0)


def rank(d, amount):
    """Ascending list of historical absolute changes. Remove only observations strictly too old."""
    live = deque()
    values = []
    n = np.zeros(len(d), np.int32)
    ge = n.copy()
    for j, (at, v) in enumerate(zip(d.tolist(), abs(amount).tolist(), strict=True)):
        while live and live[0][0] < at - 120*1440:
            _, old = live.popleft()
            pos = bisect_left(values, old)
            check(pos < len(values) and values[pos] == old, "rolling rank")
            values.pop(pos)
        n[j] = len(values)
        ge[j] = len(values) - bisect_left(values, v)
        insort(values, v)
        live.append((at, v))
    return n, ge


def within(stamp):
    return (stamp >= PRIMARY) & (stamp + 36*M <= np.where(stamp < RECENT, RECENT, END))


def cool(d):
    kept = np.zeros(len(d), bool)
    previous = -60
    for j, minute in enumerate(d):
        if minute >= previous + 60:
            kept[j] = True
            previous = minute
    return kept


def screen(p, margin, age, old, stop=END):
    # This initial warmup predates every training or ranking range used in the study.
    d = np.arange(10_200, (stop-START)//M, 5, dtype=np.int64)
    valid, narrow = bitcoin(p, d)
    present, net = exposure(margin, d, age)
    good = valid & narrow & present
    stamp = START+d*M
    n, ge = rank(d[good], net[good])
    past = np.full(len(d), -1, np.int32)
    larger = past.copy()
    past[good] = n
    larger[good] = ge
    passed = good & (net != 0) & (past >= 4096) & (larger < 180) & within(stamp)
    kept = np.zeros(len(d), bool)
    kept[passed] = cool(d[passed])
    code = np.select([~valid, ~narrow, ~present, ~within(stamp), past < 4096, net == 0,
                      larger >= 180, ~kept], [1, 2, 3, 4, 5, 6, 7, 8], default=9)
    checks = pd.DataFrame(dict(d=stamp, reason=code, n=past, ge=larger, net15=net))
    out = pd.DataFrame(dict(d=stamp[kept], arm="J", O=0))
    original = old.loc[old.d < stop].assign(arm="P")
    calls = pd.concat([original, out], ignore_index=True).sort_values(["d", "arm"], ignore_index=True)
    ix = (calls.d.to_numpy()-START)//M
    ok, quiet = bitcoin(p, ix)
    ready, gap = exposure(margin, ix, age)
    check(ok.all() and quiet.all() and ready[calls.arm == "J"].all(), "clock readiness")
    calls["b"] = calls.d - age*M
    calls["margin"] = ready.astype(int)
    calls["net15"] = gap
    calls["age"] = age
    calls["window"] = np.where(calls.d < RECENT, "primary", "recent")
    calls["month"] = pd.to_datetime(calls.d, unit="ms", utc=True).dt.strftime("%Y-%m")
    return d[good], checks, calls


def run(inputs, source, output):
    verify("INPUTS", "DESIGN", "MARKET")
    output.mkdir()
    p, m, old = perp(inputs), positions(source), old_calendar()
    frames = []
    months = []
    for age in AGES:
        eligible, checks, calls = screen(p, m, age, old)
        z = checks.loc[checks.d >= PRIMARY].copy()
        save(z, output/f"screen-{age}.csv.gz")
        z["month"] = pd.to_datetime(z.d, unit="ms", utc=True).dt.strftime("%Y-%m")
        tab = z.groupby(["month", "reason"]).size().unstack(fill_value=0)
        tab = tab.reindex(columns=range(1, 10), fill_value=0)
        tab.columns = ["perp_gap", "wide", "margin_gap", "tail", "history", "zero",
                       "rank", "cooldown", "issued"]
        months.append(tab.reset_index().assign(age=age))
        frames.append(calls)
        print(age, "eligible", len(eligible), "P/J", calls.groupby("arm").size().to_dict())
    save(pd.concat(months), output/"attrition.csv")
    save(pd.concat(frames), output/"calendar.csv")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
