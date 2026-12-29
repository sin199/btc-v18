"""Check both lead budgets by scalar classification and enumerating conflicting directions."""
from collections import Counter, defaultdict
from pathlib import Path
import csv
import gzip
import json
import sys

HERE = Path(__file__).resolve().parent
CODES = "missing prior no_touch too_fast tied faded silent wrong hit".split()


def rows(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", newline="") as f:
        yield from csv.DictReader(f)


def same(a, b):
    if a != b:
        raise ValueError((a, b))


def outcome(line, rule):
    x, y = int(line["price"]), int(line["end"])
    first, delay = int(line["first_side"]), int(line["at"])
    if not x or not y or not int(line["path"]):
        return "missing", 0
    if int(line["pre"]) != -1:
        return "prior", 0
    if delay == -1:
        return "no_touch", 0
    if delay in range(5):
        return "too_fast", 0
    if not first:
        return "tied", 0
    if (y-x)*first <= 0:
        return "faded", 0
    side = int(line[rule])
    return ("silent" if not side else ("hit" if side == first else "wrong")), first


def allocate(n, equal, left, right, split):
    # With j of the conflicting cases given to the 2 minute call, every remaining
    # useful case is fast-only, slow-only, or both. Balance the two hit totals.
    return max(min(n, equal+left+j, equal+right+split-j, (n+equal)//2) for j in range(split+1))


def confirm(home):
    seq = defaultdict(dict)
    for item in rows(home/"observations/ledger.csv.gz"):
        if item["age"] == "5":
            k = item["window"], item["arm"], item["d"]
            lag = int(item["wait"])
            same(lag in seq[k], False)
            seq[k][lag] = item
    counts = defaultdict(Counter)
    transition = Counter()
    groups = defaultdict(Counter)
    for (window, arm, when), pair in seq.items():
        same(sorted(pair), [2, 5])
        for rule in (["B", "fade", "X"] + ["O"]*(arm == "P")):
            key = window, arm, rule
            (p, a), (q, b) = [outcome(pair[w], rule) for w in (2, 5)]
            counts[key, "2"][p] += 1
            counts[key, "5"][q] += 1
            transition[(*key, p, q)] += 1
            if rule == "X":
                code = {0: "neither", 1: "only2", 2: "only5", 3: "same" if a == b else "opposed"}
                groups[window, arm][code[bool(a)+2*bool(b)]] += 1
    m = len(counts)
    for r in rows(home/"lead/breakdown.csv"):
        counter = counts.pop(((r["window"], r["arm"], r["method"]), r["wait"]))
        same(sum(counter.values()), int(r["n"]))
        same(sum(counter[k] for k in ("hit", "silent", "wrong")), int(r["eligible"]))
        for k in CODES:
            same(counter[k], int(r[k]))
    same(len(counts), 0)
    same(m, 28)
    keys = set()
    for r in rows(home/"lead/transitions.csv"):
        k = tuple(r[s] for s in ("window", "arm", "method", "at_2", "at_5"))
        same(k in keys, False)
        keys.add(k)
        same(int(r["count"]), transition.pop(k, 0))
    same(len(transition), 0)
    same(len(keys), 14*9*9)
    for r in rows(home/"lead/timing.csv"):
        c = groups.pop((r["window"], r["arm"]))
        n = sum(c.values())
        same(n, int(r["n"]))
        for s in ["same", "only2", "only5", "opposed", "neither"]:
            same(int(r[s]), c[s])
        need = 600 if r["window"] == "primary" else 120
        same(int(r["target"]), need)
        vals = [allocate(i, c["same"], c["only2"], c["only5"], c["opposed"]) for i in range(n+1)]
        same(int(r["max_joint_hits"]) if r["max_joint_hits"] else None, vals[need] if n >= need else None)
        same(int(r["max_retained"]), max(i for i, v in enumerate(vals) if 10*v >= 7*i))
    same(len(groups), 0)
    return dict(issues=len(seq), transitions=len(keys), partitions=m, matched_caps=4)


if __name__ == "__main__":
    report = confirm(HERE)
    with Path(sys.argv[1]).open("x") as f:
        f.write(json.dumps(report, indent=2, sort_keys=True)+"\n")
    print(report)
