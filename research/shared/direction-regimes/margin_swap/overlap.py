"""Retrospective ID accounting only. Do not treat a slot displacement as same-wave lead."""
from collections import Counter, defaultdict
import csv
import gzip
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
OLD = BASE.parent/"margin_clock"
M = 60_000
RULES = ("Wait", "Swap")


def rows(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as f:
        yield from csv.DictReader(f)


def need(test, message):
    if not test:
        raise ValueError(message)


def timing(calls, window):
    table = {}
    for r in rows(OLD/"observations/ledger.csv.gz"):
        if r["window"] == window and r["age"] == "5":
            table[int(r["d"]), r["arm"], int(r["wait"])] = (int(r["actual"]), int(r["early"]))
    saved = {(r["rule"], r["side"], int(r["wait"])): r for r in rows(BASE/"results/summary.csv")
             if r["window"] == window and r["rule"] in RULES}
    witness = {}
    for rule in RULES:
        stats = defaultdict(Counter)
        for d, (arm, sign) in calls[rule].items():
            s = "long" if sign == 1 else "short"
            y, z = [table[d, arm, k] for k in (2, 5)]
            tag = {(True, True): "both", (False, False): "neither",
                   (True, False): "fast_only", (False, True): "slow_only"}[y[0] == sign, z[0] == sign]
            for side in ("all", s):
                stats[side][tag] += 1
                stats[side]["early_both"] += int(y == z == (sign, sign))
                stats[side]["n"] += 1
        for side, freq in stats.items():
            for lag, field in [(2, "fast_only"), (5, "slow_only")]:
                other = saved[rule, side, lag]
                need(freq["both"]+freq[field] == int(other["right"]) and freq["n"] == int(other["n"]),
                     "accuracy mismatch")
        witness[rule] = stats
    return witness


def match(window, calls, edge):
    by_lag = defaultdict(dict)
    for r in rows(OLD/"coverage/links.csv.gz"):
        if r["window"] != window or r["age"] != "5" or int(r["edge"]) != edge:
            continue
        touch, side, lag = int(r["touch"]), int(r["side"]), int(r["wait"])
        for arm in "PJ":
            d = int(r[arm+"_d"])
            if d and int(r[arm+"_X"]) == side:
                for rule in RULES:
                    if calls[rule].get(d) == (arm, side):
                        need(touch not in by_lag[rule, lag], "duplicated link")
                        by_lag[rule, lag][touch] = d
    truth = {int(r["touch"]): int(r["side"]) for r in rows(BASE.parent/"premium/market/waves.csv.gz")
             if r["window"] == window}
    saved = {(r["rule"], int(r["wait"])): int(r["aligned"]) for r in rows(BASE/"results/coverage.csv")
             if r["window"] == window and int(r["edge"]) == edge and r["group"] == "all"}
    joint = Counter()
    for lag in (2, 5):
        for rule in RULES:
            fresh = {}
            for t, direction in truth.items():
                for offset in range(lag+5, lag+32):
                    d = t-offset*M
                    if d in calls[rule] and calls[rule][d][1] == direction:
                        remaining = t+edge*1000-d-lag*M
                        if 5*M <= remaining <= 30*M:
                            need(t not in fresh, "two matches")
                            fresh[t] = d
            need(fresh == by_lag[rule, lag] and len(fresh) == saved[rule, lag], "market IDs")
        joint[lag] = len(by_lag["Wait", lag].keys() & by_lag["Swap", lag].keys())
    for r in rows(BASE/"results/wave_changes.csv"):
        if (r["window"] == window and r["group"] == "all" and int(r["edge"]) == edge
                and r["old"] == r["new"] == "1"):
            need(joint.pop(int(r["wait"])) == int(r["waves"]), "common count")
    need(not joint, "all transfers")
    for rule in RULES:
        a, b = by_lag[rule, 2], by_lag[rule, 5]
        common = a.keys() & b.keys()
        need(all(a[k] == b[k] for k in common), "delay changes signal ID")
        by_lag[rule, "both"] = {t: a[t] for t in common}
    totals = {}
    for lag in (2, 5, "both"):
        old, new = [by_lag[rule, lag] for rule in RULES]
        paired = old.keys() & new.keys()
        diff = Counter((old[t]-new[t])//M for t in paired)
        need(all(-25 <= d <= 25 for d in diff), "same-wave timing span")
        totals[str(lag)] = dict(total=len(truth), wait=len(old), swap=len(new), common=len(paired),
                                new_only=len(new)-len(paired), lost=len(old)-len(paired),
                                minutes_earlier={str(k): v for k, v in diff.items()})
    return totals


def run():
    result = {}
    for w in ("primary", "recent"):
        calls = {name: {} for name in RULES}
        for r in rows(BASE/"choices.csv"):
            if r["window"] != w:
                continue
            for rule, action in (("Wait", "replaced"), ("Swap", "offer")):
                if r["action"] in ("wait", action):
                    d = int(r["d"])
                    need(d not in calls[rule], "duplicated timestamp")
                    calls[rule][d] = r["arm"], int(r["X"])
        result[w] = dict(direction=timing(calls, w),
                         coverage={str(k): match(w, calls, k) for k in (0, 59)})
    return result


if __name__ == "__main__":
    result = run()
    with Path(sys.argv[1]).open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write("\n")
