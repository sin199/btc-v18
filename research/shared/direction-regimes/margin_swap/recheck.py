"""Independent Python and Decimal replay. No imports from the timing policy or its scorer."""
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import json
from math import isclose
from pathlib import Path
from statistics import median
import sys

import numpy as np

from index_gap.chronology_quick import prices

HOME = Path(__file__).resolve().parent
ROOT = HOME.parent
M = 60_000
BASE = 1701388800000
WINDOWS = ("primary", "recent")
DELAYS = (2, 5)
CONTROLS = ("Wait", "First", "FirstO", "WaitO", "FirstF", "WaitF", "XX")
METHODS = ("Swap", *CONTROLS, "SwapB", "SwapF")
DOLLAR = ("gross", "funding", "net7", "net15")
INTEGER = ("n", "issued", "right", "pre_hit", "early_hit", "priced", "funded",
           "flat", "suspect", "path_missing", "unpriced")
CALENDAR = [f"{2023+(i+11)//12}-{(i+11)%12+1:02d}" for i in range(36)]


def rows(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as f:
        yield from csv.DictReader(f)


def verify(ok, detail):
    if not ok:
        raise ValueError(detail)


def check(row, **targets):
    for key, target in targets.items():
        if target is None:
            ok = row[key] == ""
        elif isinstance(target, (str, int)):
            ok = row[key] == str(target)
        else:
            ok = isclose(float(row[key]), float(target), rel_tol=1e-11, abs_tol=2e-10)
        verify(ok, (key, row[key], target, row))


def month(t):
    return datetime.fromtimestamp(t/1000, timezone.utc).strftime("%Y-%m")


def data():
    funds = {int(r["event_ms"]): Decimal(r["mark"])*100*Decimal(r["rate"])
             for r in rows(ROOT/"onset_clock/settlements.csv")}
    dates = sorted(funds)
    book = prices()
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        flags = z["suspect"]
    truth = {}
    for row in rows(HOME/"masks.csv"):
        t, lag, prior, up, down, missing = map(int, row.values())
        start = t+lag*M
        opened, a = book(start)
        closed, b = book(start+30*M)
        verify(a and b and (t, lag) not in truth and lag in DELAYS, "observations")
        i = (start-BASE)//M
        ix, end = bisect_right(dates, opened), bisect_right(dates, closed)
        fee = sum((funds[k] for k in dates[ix:end]), Decimal(0))
        verify(end-ix in (0, 1), "funding schedule")
        price_side = (b > a)-(b < a)
        first = (up | down) & -(up | down)
        barrier = int(bool(first & up))-int(bool(first & down))
        early = barrier if first >= (1 << 5) and not prior and not missing else 0
        truth[t, lag] = (price_side, early, bool(prior), a, b, fee, end-ix, int(flags[i] | flags[i+30]),
                         int(bool(missing)))
    return truth


def cash(outcome, direction):
    actual, early, pre, a, b, fee, count, flagged, missing = outcome
    verify(direction in (-1, 1), "silent in published stream")
    good = int(direction == actual)
    v = dict(n=1, issued=1, right=good, pre_hit=int(pre), early_hit=int(good and early == direction),
             priced=1, funded=count, flat=int(a == b), suspect=flagged, path_missing=missing, unpriced=0,
             gross=Decimal(10000*direction*(b-a))/a, funding=10000*fee*direction/a)
    for cost in (7, 15):
        v["net"+str(cost)] = (10000*direction*(b-a-fee)-cost*(a+b))/a
    return v


def calendars():
    # Construct each pair directly from the independent sorted P and J clocks.
    src = defaultdict(list)
    for r in rows(ROOT/"margin_clock/locked/calls.csv"):
        if r["age"] == "5":
            src[r["window"], r["arm"]].append({k: int(r[k]) for k in ("d", "B", "X", "O", "fade", "score_X")})
    groups = defaultdict(dict)
    slots = {}
    for w in WINDOWS:
        p, j = [sorted(src[w, a], key=lambda r: r["d"]) for a in "PJ"]
        jt = [x["d"] for x in j]
        for k, first in enumerate(p[::2]):
            i = k*2
            second = p[i+1] if i+1 < len(p) else None
            start = bisect_right(jt, first["d"])
            offers = []
            for r in j[start:]:
                if second and r["d"] >= second["d"]:
                    break
                offers.append(r)
            choice = offers[0] if offers else second
            previous = p[max(0, i-40):i]
            above = sum(abs(r["score_X"]) >= abs(first["score_X"]) for r in previous)
            old = first if first["score_X"] and (not previous or above*2 < len(previous)) else second
            plan = {"First": (first, "X"), "FirstF": (first, "fade"), "FirstO": (first, "O"),
                    "Wait": (second, "X"), "WaitF": (second, "fade"), "WaitO": (second, "O"),
                    "XX": (old, "X"), "Swap": (choice, "X"), "SwapB": (choice, "B"), "SwapF": (choice, "fade")}
            for key, (r, name) in plan.items():
                if r:
                    groups[w, key][k+1] = (r["d"], r[name], r["B"])
            if second:
                slots[w, k+1] = ([second]+offers[:1], [first, *offers, second])
    return groups, slots


def score(groups, labels, out):
    tally, detail = defaultdict(Counter), {}
    money = 0
    for (w, method), dates in groups.items():
        for slot, (t, sign, pure) in dates.items():
            for delay in DELAYS:
                v = cash(labels[t, delay], sign)
                detail[w, delay, slot, method] = (t, sign, pure, v)
                for side in ("all", "long" if sign == 1 else "short"):
                    for m in (month(t), ""):
                        tally[w, delay, method, side, m].update(v)
                money += 1
    found = set()
    for name in ("summary.csv", "months.csv.gz"):
        for r in rows(out/name):
            key = r["window"], int(r["wait"]), r["rule"], r["side"], r.get("month", "")
            verify(key not in found, "duplicate score")
            found.add(key)
            v = tally[key]
            check(r, **{k: v[k] for k in INTEGER},
                  **{k: v[k]/v["n"] if v["n"] else None for k in DOLLAR},
                  accuracy=v["right"]/v["n"] if v["n"] else None)
    verify(len(found) == 38*2*10*3 and set(tally) == found, "missing output rows")
    refs = {"1X": "First", "2X": "Wait", "XX": "XX"}
    old = 0
    for r in rows(ROOT/"margin_clock/paired/summary.csv"):
        if r["arm"] == "P" and r["rule"] in refs:
            v = tally[r["window"], int(r["wait"]), refs[r["rule"]], r["side"], ""]
            check(r, n=v["n"], right=v["right"], early_right=v["early_hit"],
                  net7=v["net7"]/v["n"], net15bp=v["net15"]/v["n"])
            old += 1
    verify(old == 36, "parent baselines")
    return tally, detail, dict(cashflows=money, score_rows=len(found), original_baselines=old)


def pairs(detail, slots, out):
    expected = {(w, lag, k) for w, k in slots for lag in DELAYS}
    collected = defaultdict(list)
    for r in rows(out/"pairs.csv.gz"):
        w, h, k = r["window"], int(r["wait"]), int(r["slot"])
        expected.remove((w, h, k))
        a, b = (detail[w, h, k, xx] for xx in ("Swap", "Wait"))
        lead = (b[0]-a[0])//M
        check(r, advance_min=lead)
        for label, info in (("new", a), ("old", b)):
            t, sign, base, stats = info
            facts = dict(d=t, sign=sign, month=month(t), B=base,
                         arm="J" if lead and label == "new" else "P",
                         **{u: stats[u] for u in ("right", "early_hit", "net7", "net15")})
            check(r, **{key+"_"+label: value for key, value in facts.items()})
        tags = ["complete", "advanced" if lead else "same_time"]
        if lead:
            tags.extend(["advanced_long" if a[1] == 1 else "advanced_short",
                         "advanced_agree" if a[1] == a[2] else "advanced_differ"])
        for tag in tags:
            collected[w, h, tag].append((lead, month(a[0]) != month(b[0]), a[3], b[3]))
    verify(not expected, "pair omission")
    rows_checked = 0
    for r in rows(out/"changes.csv"):
        cases = collected.pop((r["window"], int(r["wait"]), r["group"]))
        n = len(cases)
        cross = Counter((v["right"], z["right"]) for _, _, v, z in cases)
        check(r, n=n, both=cross[1, 1], fixed=cross[1, 0], lost=cross[0, 1], neither=cross[0, 0],
              delta=cross[1, 0]-cross[0, 1], median_min=median(x[0] for x in cases),
              different_month=sum(y[1] for y in cases))
        for name, idx in (("new", 2), ("old", 3)):
            check(r, **{"early_"+name: sum(x[idx]["early_hit"] for x in cases)},
                  **{key+"_"+name: sum(x[idx][key] for x in cases)/n for key in ("net7", "net15")})
        rows_checked += 1
    verify(not collected, "change omission")
    return dict(paired_rows=2*len(slots), change_rows=rows_checked)


def exact(slots, labels, out):
    # DP retains only the highest slower-lag count at each exact faster-lag count.
    n = 0
    for r in rows(out/"limits.csv"):
        index = {"first_offer_or_wait": 0, "all_in_slot": 1}[r["menu"]]
        options = [val[index] for (window, slot), val in slots.items() if window == r["window"]]
        frontier = {0: 0}
        freq = Counter()
        for candidates in options:
            hits = {tuple(int(labels[q["d"], h][0] == q["X"]) for h in DELAYS) for q in candidates}
            nxt = {}
            for f, g in hits:
                for i, j in frontier.items():
                    nxt[i+f] = max(nxt.get(i+f, -1), j+g)
            frontier = nxt
            if (1, 1) in hits:
                freq["both"] += 1
            elif (1, 0) in hits and (0, 1) in hits:
                freq["split"] += 1
            else:
                freq["fast" if (1, 0) in hits else "slow" if (0, 1) in hits else "neither"] += 1
        check(r, slots=len(options), need=(7*len(options)+9)//10,
              cap=max(min(i, j) for i, j in frontier.items()),
              **{item: freq[item] for item in ("both", "split", "fast", "slow", "neither")})
        n += 1
    verify(n == 4, "limits rows")
    return n
