"""Exact ex-post bound when a selector must honor agreement. No tradable labels exported."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from near.inputs import csv
from first_move import train
from premium.files import check, require_files
from .source import ROOT, verify

POOLS = ["O", "OX", "OCMX", "OCMXLZ", "OEJ", "OCMXLZEJ"]


def targets(n):
    return (7*n+9)//10


def endpoints(d, free, truth):
    """A disputed row with opposite truths can satisfy either lag, never both."""
    check(np.all(np.abs(truth) == 1), "two strictly signed moves needed")
    fixed = ((truth == d[:, None]) & ~free[:, None]).sum(axis=0)
    split = int((free & (truth[:, 0] != truth[:, 1])).sum())
    a, b = map(int, fixed + free.sum())
    return a, b, split, min(a, b, (a + b - split)//2)


def ranges(d, free, truth):
    # Counts of rows, lower and upper cost-free long counts, by outcome (++,+-,-+,--).
    k = 2 * (truth[:, 0] < 0) + (truth[:, 1] < 0).astype(int)
    num = np.bincount(k, minlength=4)
    minimum = np.bincount(k[(d > 0) & ~free], minlength=4)
    maximum = num - np.bincount(k[(d < 0) & ~free], minlength=4)
    return num, minimum, maximum


def outside(d, free, truth, per_side, floor=100):
    """Min edits in unanimous rows. Distance to an integer interval costs one per count."""
    counts, lo, hi = ranges(d, free, truth)
    n = len(d)
    total = np.arange(n+1)[:, None]                        # proposed total number of longs
    u = np.arange(counts[0]+1)[None, :]                    # longs in price class ++
    down = counts[3] + counts[[2, 1]]                      # down moves, by delay
    rest = total - u
    # If y is the number of long hits, short hits are down-total+y.
    # Per-side targets imply the overall target by addition and integer rounding.
    if per_side:
        needed = [np.maximum(targets(total), targets(n-total)+total-k) for k in down]
        good = (total >= floor) & (total <= n-floor)
    else:
        needed = [(targets(n)+total-k+1)//2 for k in down]
        good = np.ones_like(total, dtype=bool)
    lower = [np.maximum(0, lim-u) for lim in needed] + [np.zeros_like(rest)]
    possible = good & (rest >= sum(lower)) & (rest <= sum(counts[1:]))
    fee = np.maximum(0, lo[0]-u) + np.maximum(0, u-hi[0])
    # Over the remaining three classes the cost curve is flat between the sums
    # of their minimum-cost intervals. Each step outside those sums costs one.
    start = stop = 0
    for j, minimum in enumerate(lower, 1):
        possible &= minimum <= counts[j]
        fee = fee + np.maximum(0, minimum-hi[j])
        start = start + np.maximum(minimum, lo[j])
        stop = stop + np.maximum(minimum, hi[j])
    cost = fee + np.maximum(0, start-rest) + np.maximum(0, rest-stop)
    return int(cost[possible].min()) if possible.any() else -1


def run(dest):
    verify("CONSENSUS_PLAN", "CONSENSUS_CODE", "RESULTS", "LOCK")
    train.verify("LOCK")
    require_files("ARRIVAL_GRID", "FLOOR_RESULTS")
    dest.mkdir()
    top = ROOT.parent
    a = pd.read_csv(ROOT/"locked/votes.csv.gz")
    b = pd.read_csv(top/"first_move/locked/votes.csv.gz")
    v = a.merge(b[["t","O","E","J"]], on=["t", "O"], validate="1:1")
    check(len(v) == len(a) and v[list(POOLS[-1])].abs().eq(1).all().all(), "signed inputs")
    tape = pd.read_csv(top/"premium/arrival/grid.csv.gz")
    prior = pd.read_csv(top/"premium/pace/floor/results/minimum.csv").set_index("model")
    stats, seconds, groups = [], [], []
    for panel, n in [("H", 603), ("P", 787)]:
        rows = v[(v.panel == panel) & (v.window == "primary")].sort_values("t")
        prices = tape[tape.t.isin(rows.t)].sort_values(["t", "lag"])
        clock = np.arange(180, 361)
        check(len(rows) == n and np.array_equal(prices.t, np.repeat(rows.t.values, len(clock))) and
              np.array_equal(prices.lag, np.tile(clock, n)), "complete second paths")
        truth = np.where((prices.entry > 0) & (prices.end > 0),
                         np.sign(prices.end - prices.entry), 0).reshape(n, len(clock))
        y = truth[:, [0, -1]]
        d = rows.O.to_numpy()
        for pool in POOLS:
            free = rows[list(pool)].ne(rows.O, axis=0).any(axis=1).to_numpy()
            a, b, split, joint = endpoints(d, free, y)
            total = outside(d, free, y, False)
            side = outside(d, free, y, True)
            check(total >= 0 and side >= total and ((joint >= targets(n)) == (total == 0)), "feasibility")
            if pool == "O":
                p = prior.loc[panel]
                check((a, b, joint, total, side) ==
                      (p.old_fast, p.old_slow, p.weaker_ceiling, p.total_min_changes, p.side_min_changes),
                      "unanimity equals RG14")
            best = ((truth != 0) & ((d[:, None] == truth) | free[:, None])).sum(axis=0)
            check((int(best[0]), int(best[-1])) == (a, b), "separate endpoints")
            upper = min(joint, int(best.min()))
            stats.append(dict(panel=panel, pool=pool, n=n, disputed=int(free.sum()), unanimous=int((~free).sum()),
                              required=targets(n), max180=a, max360=b, split=split, joint=joint, rate=joint/n,
                              relaxed_keep600=min(1., joint/600), outside_overall=total, outside_sides=side,
                              seconds_upper=upper, seconds_rate=upper/n))
            seconds.append(pd.DataFrame(dict(panel=panel, pool=pool, lag=clock, individual_upper=best)))
            counts, low, high = ranges(d, free, y)
            for code, m, l, h in zip(["UU", "UD", "DU", "DD"], counts, low, high, strict=True):
                groups.append(dict(panel=panel, pool=pool, moves=code, n=m, agree_long=l,
                                   agree_short=m-h, disputed=h-l))
    csv(pd.DataFrame(stats), dest/"bounds.csv")
    csv(pd.DataFrame(groups), dest/"patterns.csv")
    csv(pd.concat(seconds, ignore_index=True), dest/"seconds.csv.gz")
    print(pd.DataFrame(stats).to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
