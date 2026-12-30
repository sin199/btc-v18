"""Offline feasibility screen for another direction vector on exactly the same 725 historical slots.

Uses the old calendar and aggregate hit counts only. Does not evaluate candidate correctness.
"""
import argparse
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
WANT = 600
MIN_SIDE = 100


def read(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def old(calendar):
    r = HERE.parent/"receipt_path"
    x = {int(z["d"]): int(z["X"]) for z in read(r/"lock/calls.csv")
         if z["window"] == "primary" and z[calendar] == "1"}
    agg = {(int(z["minutes"]), 1 if z["side"] == "long" else -1): int(z["right"])
           for z in read(r/"results/summary.csv")
           if z["window"] == "primary" and z["calendar"] == calendar and z["rule"] == "X"
           and z["side"] != "all"}
    if len(x) != 725 or len(agg) != 4 or set(x.values()) != {-1, 1}:
        raise ValueError("Expected 725 original alerts and their four aggregate counts")
    return x, agg


def incoming(rows, x):
    candidate = {}
    for z in rows:
        if set(z) != {"d", "side"} or z["side"] not in {"0", "1", "-1"}:
            raise ValueError("Required columns d,side. Use -1, 0 or 1")
        d = int(z["d"])
        if d not in x or d in candidate:
            raise ValueError("Unexpected or duplicated timestamp")
        candidate[d] = int(z["side"])
    if candidate.keys() != x.keys():
        raise ValueError("Missing decisions. Mark withheld decisions explicitly with side=0")
    return candidate


def side_bounds(x, candidate, counts, sign):
    old_other = sum(v == -sign for v in x.values())
    keep = sum(x[d] == sign == candidate[d] for d in x)
    add = sum(x[d] == -sign and candidate[d] == sign for d in x)
    result = dict(kept=keep, flipped_in=add, issued=keep+add)
    for lag in (2, 5):
        # A retained alert can use one prior hit, a flipped alert can use one prior error.
        result[f"upper_{lag}m"] = (min(keep, counts[lag, sign]) +
                                    min(add, old_other-counts[lag, -sign]))
    result["max_retained"] = min(keep+add, min(result["upper_2m"], result["upper_5m"])*10//7)
    return result


def screen(x, candidate, counts):
    if x.keys() != candidate.keys() or not set(candidate.values()) <= {-1, 0, 1}:
        raise ValueError("mismatched decisions")
    long = side_bounds(x, candidate, counts, 1)
    short = side_bounds(x, candidate, counts, -1)
    need = (7*WANT+9)//10
    flips = long["flipped_in"]+short["flipped_in"]
    floor = max(0, need-min(counts[m, 1]+counts[m, -1] for m in (2, 5)))
    capacity = long["max_retained"]+short["max_retained"]
    impossible = capacity < WANT or min(long["max_retained"], short["max_retained"]) < MIN_SIDE
    return dict(status="impossible" if impossible else "not_ruled_out", slots=len(x),
                emitted=long["issued"]+short["issued"], min_flips_needed=floor, changes=flips,
                min_right_each=need, max_kept_bound=capacity, long=long, short=short)


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calendar", choices=["Swap", "Wait"], default="Swap")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", action="store_true", help="write d,side with original X as the example")
    mode.add_argument("--file", type=Path, help="local candidate CSV, no network access")
    mode.add_argument("--demo", action="store_true", help="demonstrate with the frozen USD directions")
    args = p.parse_args()
    x, aggregate = old(args.calendar)
    if args.template:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["d", "side"])
        writer.writerows(x.items())
        return
    if args.demo:
        records = [dict(d=r["d"], side=r["USD"]) for r in read(HERE/"lock/calls.csv") if int(r["d"]) in x]
    else:
        records = read(args.file)
    result = screen(x, incoming(records, x), aggregate)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    run()
