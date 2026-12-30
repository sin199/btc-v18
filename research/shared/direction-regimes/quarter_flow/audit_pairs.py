"""Independently match historical controls and reconstruct pair differences and uncertainty."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_source import HERE, S, M, require, write
from .audit_market import data, episodes, check_path, agree

SUBDIR = HERE/"paired"
F = ["range11", "range60", "move15", "abs_p"]
CAP = [500, 2000, 1000, 7500]
NAMES = ["resolved", "early", "too_fast", "no_hit", "unclear", "sustained", "wave", "by_anchor"]


def fixed(p, a, i):
    j = i*5
    v = []
    for size in (11, 60):
        low, high = int(p[j-size:j, 2].min()), int(p[j-size:j, 1].max())
        v.append(round(Decimal((high-low)*10**6)/low))
    ref, now = int(p[j-16, 3]), int(p[j-1, 3])
    return [*v, round(Decimal(abs(now-ref)*10**6)/ref), abs(int(a[i, 1]))]


def select(q, grid, raw):
    p = q[0]
    inv = pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'").sort_values("d")
    prev, used, memo = set(), defaultdict(set), {}
    indexed = raw.set_index(["d", "group"])

    def value(i):
        if i not in memo:
            memo[i] = fixed(p, grid, i)
        return memo[i]

    for x in inv.itertuples():
        h = (x.d-S-M)//(5*M)
        start = 1701388800000 if x.window == "primary" else 1780272000000
        ref = value(h)
        for group in ["market", "clock"]:
            best = None
            for offset in range(2016-6, 8064+7):
                week = (offset+1008)//2016
                delta = week*2016-offset
                if abs(delta) > 6:
                    continue
                j = h-offset
                if (j//288 != h//288-7*week or (S+(5*j+1)*M < start)
                        or grid[j, 7] != 1 or j in prev or j in used[group]):
                    continue
                other = value(j)
                dif = [abs(a-b) for a, b in zip(ref, other, strict=True)]
                if group == "market":
                    if any(a > b for a, b in zip(dif, CAP, strict=True)):
                        continue
                    cost = sum(v*m for v, m in zip(dif, [60, 15, 30, 4], strict=True))
                else:
                    cost = abs(delta)*5
                if best is None or cost < best[1]:
                    best = (S+(j*5+1)*M, cost, week, 5*delta, other)
            if best is None:
                best = (0, -1, 0, 0, [-1]*4)
            else:
                idx = (best[0]-S-M)//(M*5)
                used[group].update(range(idx-11, idx+12))
            r = indexed.loc[x.d, group]
            require([int(r[k]) for k in F] == ref and r.window == x.window and r.month == x.month,
                    ("treatment", x.d))
            require((r.control, r.distance, r.weeks, r["shift"], [int(r["c_"+k]) for k in F]) == best,
                    ("historical control", x.d, group))
        prev.update(range(h-11, h+12))
    require(len(inv)*2 == len(indexed), "matches")


def outcome(r):
    return [int(r.touch_side != 0), int(r.before >= 0 or r.pre_bad > 0),
            int(r.touch_side != 0 and r.first < 5), int(r.state == "untouched"),
            int(r.state in ("unknown", "both")), int(r.sustained),
            int(r.wave_start > 0), int(0 < r.received <= r.anchor_start)]


def run(bars, flow, dest):
    q = data(bars)
    reference = episodes(q[0])
    inputs = np.load(flow/"grid.npy", allow_pickle=False, mmap_mode="r")
    pairs = pd.read_csv(SUBDIR/"pairs.csv")
    select(q, inputs, pairs)
    base = pd.read_csv(HERE/"results/joined.csv.gz").query("clock == 'Q'")
    reference_rows = pd.read_csv(SUBDIR/"study/controls.csv.gz")
    for row in reference_rows.itertuples():
        check_path(q, row, reference)
    val = {(r.d, r.minutes): outcome(r) for r in base.itertuples()}
    control = {(r.d, r.minutes): outcome(r) for r in reference_rows.itertuples()}
    valid = pairs[pairs.control > 0]
    table = pd.read_csv(SUBDIR/"study/onsite.csv.gz")
    source = {(r.d, r.group): r.control for r in valid.itertuples()}
    check = set()
    for row in table.itertuples():
        require(source[row.d, row.group] == row.control and row.minutes in [2, 5], "control key")
        require([getattr(row, k) for k in NAMES] == val[row.d, row.minutes] and
                [getattr(row, "c_"+k) for k in NAMES] == control[row.control, row.minutes], "pair values")
        check.add((row.d, row.group, row.minutes))
    require(len(check) == len(table) == 2*len(valid), "paired cover")
    counts = pd.read_csv(SUBDIR/"study/summary.csv")
    draw = np.random.default_rng(30122612).choice(range(30), size=(20000, 30))
    weights = np.array([np.bincount(ids, minlength=30) for ids in draw])
    for r in counts.itertuples():
        g = valid[(valid.group == r.group) & (valid.window == r.window)]
        q1, q2, a, b = 0, 0, 0, 0
        data_by_month = defaultdict(CounterValues)
        c = NAMES.index(r.metric)
        for x in g.itertuples():
            t, u = val[x.d, r.minutes][c], control[x.control, r.minutes][c]
            data_by_month[x.month].add(t-u)
            q1 += t
            q2 += u
            a += int(t > u)
            b += int(t < u)
        require((r.treated, r.control, r.plus, r.minus, r.same_positive, r.n) ==
                (q1, q2, a, b, q1-a, len(g)) and agree(r.delta_pp, 100*(q1-q2)/len(g)), "pairs")
        months = sorted(set(pairs[pairs.window == r.window].month))
        den = np.array([data_by_month[k].n for k in months])
        gap = np.array([data_by_month[k].diff for k in months])
        leave = [100*sum(np.delete(gap, i))/sum(np.delete(den, i)) for i in range(len(gap))]
        require(agree(r.omit_low, min(leave)) and agree(r.omit_high, max(leave)), "drop-month")
        if r.window == "primary":
            lo, hi = np.percentile((weights @ gap)*100/(weights @ den), [.625, 99.375])
            require(agree(lo, r.lo) and agree(hi, r.hi), "resampling")
    write(dest, dict(controls=len(control), matches=len(valid), all_slots=len(pairs),
                     pair_outcomes=len(check), comparisons=len(counts), errors=0))


class CounterValues:
    def __init__(self):
        self.diff = self.n = 0

    def add(self, z):
        self.n += 1
        self.diff += z


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
