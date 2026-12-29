"""Elementary independent bounds and aggregate witnesses for both primary calendars."""
import csv
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sys

from index_gap.chronology_quick import prices

ROOT = Path(__file__).resolve().parent
M = ROOT.parent / "margin_clock"
SIGNS = {-1: "-", 1: "+"}
LAGS = (2, 5)


def verify(ok, reason):
    if not ok:
        raise ValueError(reason)


def match():
    # Compare every pair of forecasts, price and timestamp. Only report a frequency table.
    first = prices()
    remaining = {}
    with (M/"locked/calls.csv").open() as f:
        for r in csv.DictReader(f):
            if r["age"] != "5":
                continue
            t = int(r["d"])
            for lag in LAGS:
                key = (r["window"], r["arm"], t, lag)
                start = t + lag*60000
                verify(key not in remaining, "repeated call")
                remaining[key] = (r["B"], r["X"], *first(start), *first(start+1800000))
    pairs = defaultdict(dict)
    num = len(remaining)
    tied = missing = 0
    with gzip.open(M/"observations/ledger.csv.gz", "rt") as f:
        for r in csv.DictReader(f):
            if r["age"] != "5":
                continue
            lag = int(r["wait"])
            k = (r["window"], r["arm"], int(r["d"]), lag)
            entry, exit_ = int(r["price"]), int(r["end"])
            verify((r["B"], r["X"], int(r["entry_ms"]), entry, int(r["end_ms"]), exit_)
                   == remaining.pop(k), "mismatched calls or prices")
            truth = int(r["actual"])
            if min(entry, exit_) == 0:
                missing += 1
                verify(truth == 0, "missing price cannot hit")
            elif entry == exit_:
                tied += 1
                verify(truth == 0, "unchanged price cannot hit")
            else:
                verify(truth in SIGNS and (exit_-entry)*truth > 0, "incorrect label")
            if r["window"] == "primary":
                menu = SIGNS[int(r["X"])] if r["B"] == r["X"] else "*"
                pairs[r["arm"], k[2], menu][lag] = SIGNS.get(truth, "0")
    verify(not remaining, "missing receipts")
    tables = {arm: Counter() for arm in ("P", "J")}
    for (arm, t, menu), actual in pairs.items():
        tables[arm][menu+actual[2]+actual[5]] += 1
    return tables, dict(receipts_checked=num, tied=tied, missing=missing)


def upper(table):
    # Each alert can count toward at most one of the two chosen side-lag pairs.
    limits = {}
    for i in (1, 2):
        for j in (1, 2):
            u = sum(n for key, n in table.items() if (key[0] != "-" and key[i] == "+")
                    or (key[0] != "+" and key[j] == "-"))
            limits[f"L{LAGS[i-1]}_S{LAGS[j-1]}"] = u
    separate = {}
    for side in "+-":
        hits = min(sum(n for key, n in table.items() if key[0] in ("*", side) and key[j] == side)
                   for j in (1, 2))
        separate[side] = 10*hits//7
    u = min(limits.values())
    return dict(joint_hits=limits, side_capacity=separate,
                max_kept_bound=min(10*u//7, sum(separate.values())),
                min_outside_bound=max(0, 420-u))


def witness(table, long_fast, long_slow, flip, keep_long, keep_short):
    # For split models use the common truth when equal; otherwise partition by count.
    # All changes outside the menu in this witness occur among double misses.
    counts = Counter()
    for key, n in table.items():
        side, y = key[0], key[1:]
        if side == "*":
            long = {"++": n, "--": 0, "+-": long_fast, "-+": long_slow}[y]
        elif side == "+":
            long = n - flip if y == "--" else n
        else:
            long = 0
        verify(0 <= long <= n, "outside available group")
        counts["+", y] += long
        counts["-", y] += n-long
    result = {"kept": keep_long+keep_short, "outside": flip}
    for side, size, errors in (("+", keep_long, "--"), ("-", keep_short, "++")):
        drop = sum(n for (s, y), n in counts.items() if s == side)-size
        verify(0 <= drop <= counts[side, errors], "only discard double misses")
        counts[side, errors] -= drop
        hits = [sum(n for (s, y), n in counts.items() if s == side == y[i]) for i in (0, 1)]
        verify(size >= 100 and 10*min(hits) >= 7*size, "invalid by-side accuracy")
        result[side] = dict(kept=size, hits=hits, discarded=drop)
    return result


def run():
    tables, totals = match()
    results = {}
    # Constructed after the optimization. Only counts, no time identifiers.
    examples = {
        "J": [(6, 4, 0, 331, 261), (5, 3, 5, 330, 270)],
        "P": [(0, 0, 0, 511, 598), (0, 0, 0, 511, 598)],
    }
    for arm, table in tables.items():
        limits = upper(table)
        full, goal = [witness(table, *args) for args in examples[arm]]
        verify(full["kept"] == limits["max_kept_bound"] and full["outside"] == 0, "max proof")
        verify(goal["kept"] >= 600 and goal["outside"] == limits["min_outside_bound"], "min proof")
        results[arm] = dict(table=dict(table), limits=limits, maximum=full, minimum=goal)
    solver = json.loads((ROOT/"review.json").read_text())["groups"]
    for arm, item in results.items():
        other = solver["primary/"+arm]
        verify(item["maximum"]["kept"] == other["by_side_keep"]["objective"], "volume")
        verify(item["minimum"]["outside"] == other["by_side_outside"]["objective"], "repairs")
    return {**totals, "groups": results}


if __name__ == "__main__":
    result = run()
    with Path(sys.argv[1]).open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write("\n")
