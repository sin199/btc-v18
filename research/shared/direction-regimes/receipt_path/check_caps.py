"""Check changes by explicit switch counts, not by invoking the solver."""
from collections import Counter
from itertools import product
from pathlib import Path
import json
import sys

import numpy as np
from .schedule import HERE, check, verify, read


def native(groups, s):
    people = good = mobile = incoming_good = movable_bad = 0
    for (x, z, switch), count in groups.items():
        if x == s:
            people += count
            good += count*(z == s)
            mobile += count*switch
            movable_bad += count*(switch and z != s)
        elif switch and z == s:
            incoming_good += count
    return people, good, mobile, incoming_good, movable_bad


def range_for_side(info, leave, enter, floor):
    # Among people leaving this side, use new successes first, then neutral, then our old successes.
    people, good, _, eligible, movable_bad = info
    remaining = good-max(leave-movable_bad, 0)
    successes = min(enter, eligible)
    # For q reported, the best count is successes + min(q-enter, remaining).
    # 10*best >= 7*q iff both 3*q >= 10*(enter-successes) and 7*q <= 10*(remaining+successes).
    return max(enter, floor, (10*(enter-successes)+2)//3), min(people-leave+enter, 10*(remaining+successes)//7)


def switches(groups, n=600, floor=100):
    up, down = native(groups, 1), native(groups, -1)
    if up[1]+down[1]+up[3]+down[3] < (7*n+9)//10:
        return None
    for change in range(min(n, up[2]+down[2])+1):
        for sell in range(max(0, change-down[2]), min(change, up[2])+1):
            buy = change-sell
            a, b = range_for_side(up, sell, buy, floor)
            c, d = range_for_side(down, buy, sell, floor)
            if max(a, n-d) <= min(b, n-c):
                return change
    return None


def reconstruct(sweep, results, stats):
    paths = [r for r in read(sweep/"paths.csv") if r["window"] == "primary"]
    with np.load(sweep/"seconds.npz", allow_pickle=False) as z:
        quotes = {int(t): record for t, record in zip(z["d"], z["values"], strict=True)}
    grouped = {tuple(r[k] for k in ("calendar", "delays", "menu")):
               r for r in read(results/"fixed.csv")}
    recorded = {(r["calendar"], r["delays"], r["menu"], int(r["original"]), int(r["stable"]),
                 int(r["can_change"])): int(r["count"]) for r in read(results/"groups.csv")}
    for c, mode, menu in product(("Wait", "Swap"), ("ends", "seconds", "ms"), ("X", "XB", "free")):
        groups = Counter()
        for r in paths:
            if r[c] == "0":
                continue
            x = int(r["X"])
            if mode == "ms":
                ok = int(r["right_ms"])
                other = 180001-ok-int(r["flat_ms"])-int(r["unpriced_ms"])
                known = x if ok == 180001 else -x if other == 180001 else 0
            else:
                v = quotes[int(r["d"])]
                if mode == "ends":
                    v = v[::180]
                a, b = v[:, 1], v[:, 3]
                known = 1 if ((a > 0) & (a < b)).all() else -1 if ((b > 0) & (b < a)).all() else 0
            may = int(menu == "free" or (menu == "XB" and r["X"] != r["B"]))
            groups[x, known, may] += 1
        key = c, mode, menu
        row = grouped.pop(key)
        for g, size in groups.items():
            check(recorded.pop((*key, *g)) == size, "direction counts")
        stats["aggregate_cells"] += len(groups)
        fixed = sum(n for (s, z, mobile), n in groups.items() if s == z)
        longs, shorts = (sum(n for (s, z, m), n in groups.items() if z == side and (s == z or m)) for side in (1, -1))
        possible = longs+shorts
        for k, val in (("base_correct", fixed), ("stable_long", longs), ("stable_short", shorts),
                       ("n", sum(groups.values())), ("possible", possible), ("require", 420), ("deficit", max(420-possible, 0))):
            check(int(row[k]) == val, k)
        check(abs(float(row["ceiling"])-min(1, possible/600)) < 1e-14, "ceiling")
        check(row["min_changes_overall"] == (str(max(0, 420-fixed)) if possible >= 420 else ""), "relaxed")
        answer = switches(groups)
        check(int(row["sides_feasible"]) == int(answer is not None), "infeasible")
        check(row["min_changes_with_sides"] == ("" if answer is None else str(answer)), "cost")
        stats["fixed_problems"] += 1
        stats["feasible"] += int(answer is not None)
    check(not recorded and not grouped, "all aggregates")


def clocks(sweep, results, stats):
    summary = {r["calendar"]: r for r in read(results/"clock_limits.csv")}
    scenarios = {(r["calendar"], r["scenario"]): r for r in read(results/"scenarios.csv")}
    with np.load(sweep/"common.npz", allow_pickle=False) as z:
        values = z["counts"][0, :, 0].astype(np.int64)
    # Table of the largest denominator that can be reached with a given number of hits.
    minimum = np.array([(n*7+9)//10 for n in range(726)])
    for c, g in zip(("Wait", "Swap"), values, strict=True):
        n, h = g[:, 0], g[:, 1]
        all_h = h.sum(axis=0)
        border = minimum.searchsorted(h, side="right")-1
        cap = np.minimum(n, border)
        cap_both = (cap[0]+cap[1]) * ((cap[0] >= 100) & (cap[1] >= 100))
        best_n = minimum.searchsorted(all_h, side="right")-1
        r = summary.pop(c)
        check(len(all_h) == int(r["clock_ms"]) == 180001, "duration")
        check(int(r["fail_aggregate"]) == (best_n < 600).sum()
              and int(r["fail_with_sides"]) == (cap_both < 600).sum(), "impossible")
        check(int(r["min_new_correct"]) == max(420-max(all_h), 0) and
              int(r["max_new_correct"]) == max(420-min(all_h), 0), "hit gap")
        check(int(r["fewest_at_70"]) == min(cap_both) and int(r["most_at_70"]) == max(cap_both), "sides")
        for name, k in (("fast", 0), ("slow", 180000), ("worst", int(np.where(all_h == min(all_h))[0][0])),
                        ("best", int(np.where(all_h == max(all_h))[0][0])),
                        ("most_with_sides", int(np.where(cap_both == max(cap_both))[0][0]))):
            row = scenarios.pop((c, name))
            for field, val in (("ms", 120000+k), ("slots", int(n[:, k].sum())), ("hits", all_h[k]),
                               ("new_correct_needed", max(0, 420-all_h[k])), ("long_hits", h[0, k]),
                               ("short_hits", h[1, k]), ("max_at_70", best_n[k]), ("max_long_at_70", cap[0, k]),
                               ("max_short_at_70", cap[1, k]), ("max_with_sides", cap_both[k])):
                check(int(row[field]) == val, (name, field))
            check(abs(min(1, all_h[k]/600)-float(row["best_rate_with_600"])) < 1e-14, "relaxed rate")
        stats["deletion_clocks"] += len(all_h)
    check(not scenarios and not summary, "scope")


def run(sweep, results, dest):
    verify("PINS", "LOCK", "METHOD", "RULES", "EXTENSION")
    stats = Counter()
    reconstruct(sweep, results, stats)
    clocks(sweep, results, stats)
    with dest.open("x") as f:
        json.dump(stats, f, sort_keys=True, indent=2)
        f.write("\n")
    print(dict(stats))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
