"""Select matched past opportunities using the locked UTC record. Never inspect forward prices."""
from bisect import bisect_left, insort
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import M, START, check, perp, save
from .flow import HERE, read_grid, verify
from .receipts import WINDOWS, DAY

LIMITS = np.array([500, 2000, 1000, 7500], dtype=np.int64)
SCALE = 30000
FACTORS = ("range11", "range60", "move15", "abs_p")
GROUPS = ["clock", "market"]


def rounded(n, denom):
    x, r = divmod(n*1_000_000, denom)
    return x+int((2*r > denom) or (2*r == denom and x % 2 == 1))


def current(p, h, z):
    vals = []
    for k in (11, 60):
        low, high = int(p[h-k:h, 2].min()), int(p[h-k:h, 1].max())
        vals.append(rounded(high-low, low))
    begin, end = int(p[h-16, 3]), int(p[h-1, 3])
    return np.array([*vals, rounded(abs(end-begin), begin), abs(int(z))], dtype=np.int64)


def close(before, t):
    j = bisect_left(before, t-60*M+1)
    return j < len(before) and before[j] < t+60*M


def search(trade, at, minimum, eligible, values, past, taken, market):
    possible = []
    for weeks in (1, 2, 3, 4):
        ref = trade-weeks*7*DAY
        for shift in range(-30, 31, 5):
            u = ref+shift*M
            if (u < minimum or u//DAY != ref//DAY or u not in eligible or close(past, u)
                    or close(taken, u)):
                continue
            comp = values(u)
            gap = abs(comp-at)
            if market and (gap > LIMITS).any():
                continue
            penalty = int(gap @ (SCALE//LIMITS)) if market else abs(shift)
            possible.append((penalty, -u, shift, weeks, comp.tolist()))
    if not possible:
        return [0, -1, 0, 0, [-1]*4]
    score, neg, step, weeks, other = min(possible)
    insort(taken, -neg)
    return [-neg, score, step, weeks, other]


def select(bars, flow):
    data = read_grid(flow)
    p = perp(bars)
    good = data[data.ok.eq(1)]
    valid = dict(zip((START+(good.h+1)*M).tolist(), good.p.tolist(), strict=True))
    frozen = pd.read_csv(HERE/"lock/calls.csv", usecols=["d", "clock", "window", "month"])
    calls = frozen[frozen.clock == "Q"].sort_values("d")
    records = []
    store = {}
    history = []
    used = {k: [] for k in GROUPS}

    def values(t):
        if t not in store:
            store[t] = current(p, (t-START)//M-1, valid[t])
        return store[t]

    for row in calls.itertuples(index=False):
        now = int(row.d)
        x = values(now)
        for key in GROUPS:
            other, distance, shift, weeks, y = search(now, x, WINDOWS[row.window][0],
                                             valid, values, history, used[key], key == "market")
            check(other < now, "past only")
            info = dict(window=row.window, month=row.month, group=key, d=now, control=other,
                        distance=distance, weeks=weeks, shift=shift)
            info.update(dict(zip(FACTORS, x, strict=True)))
            info.update({"c_"+k: v for k, v in zip(FACTORS, y, strict=True)})
            records.append(info)
        history.append(now)
    return pd.DataFrame(records)


def run(bars, flow, dest):
    verify("ORIGIN", "GRID", "LOCK", "MATCH_CODE")
    out = select(bars, flow)
    save(out, dest)
    print(out[out.control > 0].groupby(["window", "group"]).size())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
