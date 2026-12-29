"""Independent endpoint settlement, message-first wave joins, all table cells and bootstrap."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import csv
from decimal import Decimal as D
import gzip
import json
import math
from pathlib import Path
import sys

import numpy as np
from .schedule import HERE, ROOT, check, verify, read

CALS = ("Wait", "Swap")
W = ("primary", "recent")
OPP = ("X", "Reverse", "B", "Fade", "Long", "Short")
NAMES = ("Guard", *OPP, "B_kept", "Fade_kept")
CASH = ("gross", "funding", "net7", "net15")
COUNTS = ("n", "issued", "right", "cancelled", "cancelled_right", "priced", "unpriced", "flat", "funded",
          "pre_hit", "early_hit", "ambiguous_first", "no_hit", "cancelled_early")
MONTH = [f"{2023+(k+11)//12}-{(k+11)%12+1:02}" for k in range(36)]
DATES = {"primary": MONTH[:30], "recent": MONTH[30:]}
M = 60000


def gzip_rows(path):
    with gzip.open(path, "rt") as f:
        yield from csv.DictReader(f)


def close(value, ref, detail):
    if ref is None:
        check(value == "", detail)
    else:
        check(math.isclose(float(value), float(ref), abs_tol=1e-9, rel_tol=0), (detail, value, ref))


def predicted(rec, name, delay):
    flag = "reverse_expires" if name == "Reverse" else "expires"
    keep = int(rec["available"]) <= delay*M < int(rec[flag])
    typ = name.split("_")[0]
    s = {"Long": 1, "Short": -1, "B": int(rec["B"]), "Fade": int(rec["fade"])}.get(typ, int(rec["X"]))
    return s, (keep if name in ("Guard", "Reverse", "B_kept", "Fade_kept") else True)


def reconcile(sweep, table, stats):
    with np.load(sweep/"seconds.npz", allow_pickle=False) as z:
        grid = {(int(t), m): row[i] for t, row in zip(z["d"], z["values"], strict=True)
                for m, i in [(2, 0), (5, -1)]}
    calls = {int(r["d"]): r for r in read(HERE/"expiry.csv")}
    prior = {}
    for r in gzip_rows(ROOT/"margin_clock/observations/ledger.csv.gz"):
        time = int(r["d"])
        if r["age"] != "5" or time not in calls:
            continue
        if calls[time]["arm"] != r["arm"]:
            stats["other_arm_same_clock_excluded"] += 1
            continue
        link = time, r["arm"], int(r["wait"])
        check(link not in prior, "unique exact source")
        prior[link] = r
    check(len(prior) == 2*len(calls), "endpoint population")
    fees = {int(r["event_ms"]): D(r["rate"])*D(r["mark"])*100 for r in read(ROOT/"onset_clock/settlements.csv")}
    dates = sorted(fees)
    for r in gzip_rows(table/"endpoints.csv.gz"):
        t, m = int(r["d"]), int(r["minutes"])
        key = t, m
        k = calls[t]
        older = prior.pop((t, k["arm"], m))
        check(all(k[y] == r[y] for y in k), "rule columns")
        obs = list(map(int, grid.pop(key)))
        labels = ("entry_ms", "entry", "end_ms", "end", "pre_sec", "hit_sec", "first_side")
        check([int(r[y]) for y in labels] == obs and int(r["received"]) == t+m*M, "endpoints")
        check(all(r[y] == older["price" if y == "entry" else y] for y in
                  ("X", "B", "fade", "month", "arm", "entry_ms", "entry", "end_ms", "end",
                   "priced", "event", "actual")), "previous mark")
        for policy in ("Guard", "Reverse"):
            check(int(r[policy.lower()]) == predicted(k, policy, m)[1], "retention")
        a, x, b, y, pre, first, sign = obs
        ok = bool(x and y)
        actual = (int(y > x)-int(y < x)) if ok else 0
        hit = actual if pre == -1 and 300 <= first <= 1799 and sign == actual else 0
        check(int(r["actual"]) == actual and int(r["early"]) == hit and bool(int(r["priced"])) == ok, "labels")
        when = dates[bisect_right(dates, b)-1] if b >= dates[0] else 0
        if not ok or when <= a:
            when = 0
        check(int(r["event"]) == when, "event time")
        paid = fees.get(when, D(0))
        amount = D(y-x)*10000/x if ok else None
        debit = paid*10000/x if ok else None
        turns = D(x+y)/x if ok else None
        for item in (r, older):
            for name, v in (("move", amount), ("fee", debit), ("turnover", turns)):
                close(item[name], v, name)
        stats["funding_events"] += int(bool(when))
        stats["old_ledger_quotes"] += 1
        stats["strict_change_vs_minute"] += int(int(older["early"]) != hit)
        yield k, m, ok, actual, hit, pre, first, sign, x, y, when, paid
    check(not prior and not grid, "prior ledger span")


def rebuild(sweep, table, stats):
    buckets = defaultdict(Counter)
    for k, m, ok, actual, hit, pre, first, sign, x, y, when, paid in reconcile(sweep, table, stats):
        for c in CALS:
            if not int(k[c]):
                continue
            for rule in NAMES:
                side, keep = predicted(k, rule, m)
                entry = Counter(n=1)
                if not keep:
                    entry.update(dict(cancelled=1, cancelled_right=int(actual == side), cancelled_early=int(hit == side)))
                else:
                    entry.update(dict(issued=1, right=int(side == actual), early_hit=int(side == hit), priced=int(ok),
                                      funded=int(bool(when)), unpriced=int(not ok), flat=int(ok and actual == 0),
                                      pre_hit=int(pre != -1), ambiguous_first=int(first != -1 and not sign),
                                      no_hit=int(first < 0 and x > 0)))
                    if ok:
                        signed = side*(y-x)
                        entry["gross"] = D(signed)*10000/x
                        entry["funding"] = paid*side*10000/x
                        for cost in (7, 15):
                            entry["net"+str(cost)] = ((signed-side*paid)*10000-cost*(x+y))/x
                for label in ("all", "long" if side == 1 else "short"):
                    for month in ("", k["month"]):
                        buckets[k["window"], c, m, rule, label, month].update(entry)
    for kind in ("summary.csv", "months.csv.gz"):
        rows = read(table/kind) if kind.endswith(".csv") else gzip_rows(table/kind)
        runs = set()
        for r in rows:
            key = (r["window"], r["calendar"], int(r["minutes"]), r["rule"], r["side"], r.get("month", ""))
            check(key not in runs and (key[-1] in DATES[key[0]] if "month" in r else key[-1] == ""), key)
            runs.add(key)
            acc = buckets[key]
            for name in COUNTS:
                check(int(r[name]) == acc[name], (key, name))
            for name, denom, col in (("accuracy", "issued", "right"), ("per_slot", "n", "right"),
                                     ("early_rate", "issued", "early_hit")):
                close(r[name], acc[col]/acc[denom] if acc[denom] else None, name)
            for name in CASH:
                close(r[name], acc[name]/acc["priced"] if acc["priced"] else None, name)
        check(len(runs) == (36 if "month" in r else 2)*2*2*9*3, "month and summary size")
        stats["verified_groups"] += len(runs)
    return buckets


def compare_old(buckets, sweep, stats):
    old = ROOT/"margin_swap"
    counts = json.loads((old/"overlap.json").read_text())
    for row in read(old/"results/summary.csv"):
        if row["rule"] not in CALS:
            continue
        key = row["window"], row["rule"], int(row["wait"]), "X", row["side"], ""
        group = buckets[key]
        for field in ("n", "issued", "right", "priced", "funded", "flat", "unpriced"):
            check(int(row[field]) == group[field], (field, key))
        for field in CASH:
            close(row[field], group[field]/group["priced"], field)
        stats["previous_endpoint_groups"] += 1
    for r in read(sweep/"stability.csv"):
        prior = counts[r["window"]]["direction"][r["calendar"]][r["side"]]
        for item in ("n", "both", "neither"):
            check(prior[item] == int(r[item]), item)
        check(prior["fast_only"]+prior["both"] == int(r["first_correct"]) and
              prior["slow_only"]+prior["both"] == int(r["last_correct"]), "previous pairs")
        stats["previous_joint_groups"] += 1


def wave_check(table, stats):
    old = {(r["window"], r["rule"], int(r["wait"]), int(r["edge"]), r["group"]): r
           for r in read(ROOT/"margin_swap/results/coverage.csv") if r["rule"] in CALS}
    prior_links = {(r["window"], r["calendar"], int(r["minutes"]), int(r["edge"]), int(r["d"])): r
                   for r in read(table/"links.csv")}
    check(len(prior_links) == sum(1 for r in read(table/"links.csv")), "link uniqueness")
    expected = {}
    for r in read(table/"waves.csv"):
        key = r["window"], r["calendar"], int(r["minutes"]), int(r["edge"]), r["rule"], r["group"]
        check(key not in expected, "wave group duplicate")
        expected[key] = r
    all_events = list(gzip_rows(ROOT/"premium/market/waves.csv.gz"))
    calls = list(read(HERE/"expiry.csv"))
    for w in W:
        waves = {int(r["touch"]): int(r["side"]) for r in all_events if r["window"] == w}
        group_totals = Counter(waves.values())
        stats["reference_waves"] += len(waves)
        for c in CALS:
            for minutes in (2, 5):
                for edge in (0, 59):
                    times = sorted(t+edge*1000 for t in waves)
                    matched = set()
                    observed = defaultdict(Counter)
                    for k in calls:
                        if k["window"] != w or k[c] == "0":
                            continue
                        d = int(k["d"])
                        stamp = d+minutes*M
                        i = bisect_left(times, stamp+5*M)
                        if i >= len(times) or times[i] > stamp+30*M:
                            continue
                        moment = times[i]-edge*1000
                        check(moment not in matched, "duplicate assignment")
                        matched.add(moment)
                        direction = waves[moment]
                        row = prior_links.pop((w, c, minutes, edge, d))
                        check(moment == int(row["touch"]) and int(row["side"]) == direction
                              and int(row["aligned"]) == (int(k["X"]) == direction)
                              and int(row["guard"]) == predicted(k, "Guard", minutes)[1], "wave identity")
                        stats["paired_wave_links"] += 1
                        for rule in NAMES:
                            side, show = predicted(k, rule, minutes)
                            name = ("aligned" if direction == side else "opposite") if show else (
                                "lost" if direction == side else "avoided")
                            for label in ("all", "up" if direction == 1 else "down"):
                                observed[rule, label][name] += 1
                    for rule in NAMES:
                        for label, total in [("all", len(times)), ("up", group_totals[1]), ("down", group_totals[-1])]:
                            code = w, c, minutes, edge
                            r = expected.pop((*code, rule, label))
                            val = observed[rule, label]
                            val.update(dict(total=total, absent=total-val["aligned"]-val["opposite"],
                                            missed=total-val["aligned"]))
                            for field in ("total", "aligned", "opposite", "absent", "missed", "lost", "avoided"):
                                check(int(r[field]) == val[field], ("wave", field))
                            close(r["recall"], val["aligned"]/total, "coverage")
                            if rule == "X":
                                prev = old.pop((*code, label))
                                for name in ("total", "aligned", "opposite", "absent", "missed"):
                                    check(prev[name] == r[name], "previous wave "+name)
                            stats["wave_groups"] += 1
    check(not prior_links and not expected and not old, "wave table coverage")


def boot(table, groups, stats):
    gen = np.random.Generator(np.random.PCG64(29122621))
    mult = np.zeros((20000, 30), dtype=int)
    for row in mult:
        row[:] = np.bincount(gen.integers(0, 30, size=30), minlength=30)
    decisions = json.loads((table/"decision.json").read_text())
    for r in read(table/"intervals.csv"):
        c, minutes = r["calendar"], int(r["minutes"])
        labels = ["Guard", *OPP]
        def column(rule, field):
            return [groups["primary", c, minutes, rule, "all", m][field] for m in DATES["primary"]]
        def count(field):
            return np.column_stack([column(rule, field) for rule in labels])
        right, size = count("right"), count("issued")
        count_n, count_y = mult@size, mult@right
        keep = count_n.min(axis=1) > 0
        ratios = count_y[keep]/count_n[keep]
        diff = ratios[:, 0]-ratios[:, 1:].max(axis=1)
        ordered = sorted(diff)
        def quantile(f):
            point = f*(len(ordered)-1)
            bottom = int(point)
            return ordered[bottom]+(point-bottom)*(ordered[bottom+1]-ordered[bottom])
        values = right.sum(axis=0)/size.sum(axis=0)
        best = max(range(1, len(values)), key=lambda ix: values[ix])
        check(labels[best] == r["best"] and int(r["empty"]) == 20000-len(diff), "strongest")
        for field, value in (("lo", quantile(1/160)), ("hi", quantile(159/160)), ("accuracy", values[0]),
                             ("control", values[best]), ("gap", values[0]-values[best])):
            close(r[field], value, field)
        good = len(diff) == 20000 and quantile(1/160) > 0
        check(good == int(r["positive"]), "interval proof")
        all_, up, down = [groups["primary", c, minutes, "Guard", label, ""] for label in ("all", "long", "short")]
        expected = dict(volume=all_["issued"] >= 600, side_support=min(up["issued"], down["issued"]) >= 100,
                        overall=values[0] >= 0.7, by_side=all(x["right"]/x["issued"] >= 0.7 for x in (up, down)),
                        interval=bool(good))
        check(decisions[c]["gates"][str(minutes)] == expected, "gates")
        stats["resampled_comparisons"] += 1
        stats["month_draws_per_comparison"] = 20000
    for c in CALS:
        check(all(all(x.values()) for x in decisions[c]["gates"].values()) == decisions[c]["passed"], "pass")
    check(stats["resampled_comparisons"] == 4, "family")


def run(sweep, table, dest):
    verify("PINS", "LOCK", "SOURCE", "BEFORE", "MARKET", "RULES", "METHOD")
    stats = Counter()
    groups = rebuild(sweep, table, stats)
    compare_old(groups, sweep, stats)
    wave_check(table, stats)
    boot(table, groups, stats)
    with dest.open("x") as f:
        json.dump(stats, f, indent=2, sort_keys=True)
        f.write("\n")
    print(dict(stats))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
