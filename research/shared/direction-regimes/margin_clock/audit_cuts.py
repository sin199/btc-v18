"""Independent evaluation from the first-print grid. Keep only the best rate, never a threshold."""
from collections import Counter, defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path
import sys

from .offline import rows, require, prices, HERE, STEP


def cumulative(histogram):
    n = r = s = 0
    yield n, r, s
    for k in sorted(histogram, reverse=True):
        a, b, c = histogram[k]
        n, r, s = n+a, r+b, s+c
        yield n, r, s


def alternative(data, goal):
    # Solve as a direct ratio comparison, using integer products for all comparisons.
    positives, negatives = [list(cumulative(data[k])) for k in (1, -1)]
    a = max(n for n, g, h in positives if 7*n <= 10*g and 7*n <= 10*h)
    b = max(n for n, g, h in negatives if 7*n <= 10*g and 7*n <= 10*h)
    record = [(-1, 1), (-1, 1)]
    largest = 0
    for x, f, s in reversed(negatives):
        for y, h, k in reversed(positives):
            total = x+y
            if 10*(f+h) >= 7*total and 10*(s+k) >= 7*total:
                largest = max(largest, total)
            if total < goal:
                continue
            m = min(f+h, s+k)
            if m*record[0][1] > total*record[0][0]:
                record[0] = m, total
            if min(x, y) >= 100 and m*record[1][1] > total*record[1][0]:
                record[1] = m, total
    return [None if i < 0 else Fraction(i, n) for i, n in record], (a, b, largest)


def verify(front, folder):
    tests = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0, 0, 0])))
    active, issued = Counter(), Counter()
    for r in rows(folder/"locked/calls.csv"):
        if r["age"] != "5":
            continue
        d = int(r["d"])
        changes = []
        for lag in (2, 5):
            a = front(d+lag*STEP)[1]
            b = front(d+(lag+30)*STEP)[1]
            changes.append((b-a) if a and b else 0)
        for method in ("B", "X"):
            v = int(r["score_"+method])
            key = r["window"], r["arm"], method
            issued[key] += 1
            if v:
                active[key] += 1
                val = tests[key][1 if v > 0 else -1][abs(v)]
                val[0] += 1
                val[1] += v*changes[0] > 0
                val[2] += v*changes[1] > 0
    size = len(issued)
    for r in rows(folder/"cuts.csv"):
        key = r["window"], r["arm"], r["method"]
        need = 600 if key[0] == "primary" else 120
        require((int(r["n"]), int(r["signals"]), int(r["target"])) ==
                (issued.pop(key), active[key], need), "denominator")
        top, (u, v, w) = alternative(tests[key], need)
        require((u, v, u+v, w) == tuple(int(r[k]) for k in
                ("long70", "short70", "sides70", "overall70")), "70% cap")
        for label, val in zip(("ceiling", "with_support"), top, strict=True):
            if val is None:
                require(r[label] == r[label+"_ratio"] == "", "infeasible")
            else:
                require(Fraction(r[label+"_ratio"]) == val and
                        math.isclose(float(r[label]), float(val), abs_tol=1e-14), "best fraction")
    require(size == 8 and not issued, "all tests")
    return dict(groups=size, nonzero_forecasts=sum(active.values()), errors=0)


if __name__ == "__main__":
    result = verify(prices(), HERE)
    with Path(sys.argv[1]).open("x") as f:
        f.write(json.dumps(result, sort_keys=True, indent=2)+"\n")
    print(result)
