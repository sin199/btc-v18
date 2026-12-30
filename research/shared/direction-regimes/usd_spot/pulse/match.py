"""Deterministic earlier controls. Read only screens and preceding bar features."""
from bisect import bisect_left, insort
from functools import lru_cache
from math import log
from pathlib import Path
import sys
import pandas as pd

from margin_clock.common import START, PRIMARY, RECENT, M, check, save, perp
from ..forecast import HERE, verify

DAY = 1440*M
WEEK = 7*DAY
P = HERE/"pulse"


def room(previous, t):
    i = bisect_left(previous, t)
    return ((i == 0 or t-previous[i-1] >= 60*M) and (i == len(previous) or previous[i]-t >= 60*M))


def roster(p, stream):
    control = set(stream[stream.reason.isin(["rank", "flat"])].d.to_list())
    issued = stream[stream.reason == "send"].d.to_list()

    @lru_cache(None)
    def features(t):
        i = (t-START)//M
        past = p[i-60:i]
        check((past[:, 4] > 0).all() and len(past) == 60, "history")
        low, high = int(past[:, 2].min()), int(past[:, 1].max())
        return (high-low)/low, int(past[:, 6].sum())

    rows, chosen, old = [], [], []
    for d in issued:
        first = RECENT if d >= RECENT else PRIMARY
        window = "recent" if d >= RECENT else "primary"
        a, b = features(d)
        possible, within, valid = 0, 0, []
        for weeks in (1, 2, 3, 4):
            for j in range(-15, 16, 5):
                t = d-weeks*WEEK+j*M
                if t < first or t not in control:
                    continue
                possible += 1
                y, z = features(t)
                if min(a, b, y, z) <= 0 or not (.5 <= y/a <= 2 and .5 <= z/b <= 2):
                    continue
                within += 1
                if room(chosen, t) and room(old, t):
                    key = (abs(log(y/a))+abs(log(z/b)), abs(j), -t)
                    valid.append((key, t, weeks, j, y, z))
        if valid:
            key, t, w, delta, y, z = min(valid)
            insort(chosen, t)
            reason, distance = "paired", key[0]
        else:
            reason = "no_time" if possible == 0 else ("caliper" if within == 0 else "spacing")
            t, w, delta, y, z, distance = 0, 0, 0, 0., 0, -1.
        old.append(d)
        rows.append(dict(window=window, d=d, match=t, reason=reason, weeks=w, dt=delta, nearby=possible,
                         caliper=within, permitted=len(valid), range_bp=10000*a, trades=b,
                         control_bp=10000*y, control_trades=z, distance=distance))
    return pd.DataFrame(rows)


def run(folder, target):
    verify("PULSE_LOCK", "MATCH_CODE")
    out = roster(perp(folder), pd.read_csv(P/"lock/screen.csv.gz"))
    save(out, target)
    print(out.groupby(["window", "reason"]).size())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
