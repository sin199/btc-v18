"""Reverse the query. For each issued signal, visit future independent waves in the lead window."""
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys

from .audit_economics import rows, methods, expect, match, HERE


def review(home):
    waves = defaultdict(dict)
    for r in rows(home.parent/"premium/market/waves.csv.gz"):
        if r["window"] not in ("primary", "recent"):
            continue
        key = int(r["touch"])
        obj = waves[r["window"]]
        expect(key not in obj, "wave time uniqueness")
        obj[key] = int(r["side"])
    targets = {w: sorted(t) for w, t in waves.items()}
    decisions = defaultdict(list)
    for r in rows(home/"locked/calls.csv"):
        decisions[r["window"], r["age"], r["arm"]].append(r)
    lookup = {}
    counts = Counter()
    powers = Counter()
    overlap = {}
    for w, touch in targets.items():
        for age in ("5", "15", "10085"):
            p, j = [{int(c["d"]) for c in decisions[w, age, a]} for a in ("P", "J")]
            overlap[w, age] = (len(p), len(j), len(p & j), len(p | j))
            for delay in ("2", "5"):
                for edge in ("0", "59"):
                    issued = {}
                    key = w, age, delay, edge
                    for arm in ("P", "J"):
                        for c in decisions[w, age, arm]:
                            d = int(c["d"])
                            start = d+(int(delay)+5)*60000-int(edge)*1000
                            i = bisect_left(touch, start)
                            while i < len(touch) and touch[i] <= start + 25*60000:
                                expect((arm, touch[i]) not in issued, "one signal per wave")
                                issued[arm, touch[i]] = c
                                i += 1
                    for at, sign in waves[w].items():
                        both = {}
                        for arm in ["P", "J"]:
                            c = issued.get((arm, at))
                            for method in methods(arm):
                                pred = int(c[method]) if c else 0
                                both[arm, method] = pred
                                bucket = ("absent" if c is None else "silent" if pred == 0
                                          else "aligned" if pred == sign else "opposite")
                                for group in ("all", "up" if sign == 1 else "down"):
                                    counts[(*key, arm, method, group, bucket)] += 1
                        if ("P", at) in issued or ("J", at) in issued:
                            lookup[(*key, at)] = (sign, int(issued.get(("P", at), {}).get("d", 0)),
                                                   int(issued.get(("J", at), {}).get("d", 0)),
                                                   both["P", "X"], both["P", "O"], both["J", "X"])
                        for method in ("O", "X"):
                            for group in ("all", "up" if sign == 1 else "down"):
                                powers[(*key, method, group, sign*both["P", method], sign*both["J", "X"])] += 1
    number = len(lookup)
    for r in rows(home/"coverage/overlap.csv"):
        observed = tuple(int(r[k]) for k in ("P", "J", "shared", "union"))
        expect(observed == overlap.pop((r["window"], r["age"])), "shared schedule")
    for r in rows(home/"coverage/links.csv.gz"):
        out = tuple(int(r[k]) for k in ("side", "P_d", "J_d", "P_X", "P_O", "J_X"))
        key = r["window"], r["age"], r["wait"], r["edge"], int(r["touch"])
        expect(lookup.pop(key) == out, "incorrect wave link")
    joint = groups = 0
    for r in rows(home/"coverage/joint.csv"):
        key = tuple(r[k] for k in ("window", "age", "wait", "edge", "old", "group"))
        expect(powers.pop((*key, int(r["P"]), int(r["J"])), 0) == int(r["count"]), "joint")
        joint += 1
    for r in rows(home/"coverage/waves.csv"):
        key = tuple(r[k] for k in ("window", "age", "wait", "edge", "arm", "method", "group"))
        total = 0
        for name in ("aligned", "opposite", "silent", "absent"):
            n = counts.pop((*key, name), 0)
            expect(n == int(r[name]), ("wave mapping", key, name))
            total += n
        expect(total == int(r["total"]) == int(r["missed"])+int(r["aligned"]), "coverage denominator")
        match(r, "recall", int(r["aligned"])/total)
        groups += 1
    expect(not (lookup or overlap or powers or counts), "missing groups")
    expect((joint, groups) == (1296, 1224), "table size")
    return dict(waves=sum(len(x) for x in waves.values()), links=number,
                coverage_rows=groups, cross_cells=joint, errors=0)


if __name__ == "__main__":
    data = review(HERE)
    with Path(sys.argv[1]).open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")
    print(data)
