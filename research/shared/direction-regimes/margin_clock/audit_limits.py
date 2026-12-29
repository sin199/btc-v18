"""Independent check from locked decisions and public prices. No model or score tables required."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
import sys
import csv
import json

from index_gap.chronology_quick import prices

HERE = Path(__file__).resolve().parent


def ok(test, key):
    if not test:
        raise ValueError(key)


def admissible(n, a, b, c):
    required = (n*7+9)//10
    extra = max(0, required-a)
    return b >= extra and c >= extra and min(required, a)+2*extra <= n


def brute(a, b, c, d):
    return max(i+j+k+x for i, j, k, x in product(*(range(y+1) for y in (a, b, c, d)))
               if 7*(i+j+k+x) <= 10*min(i+j, i+k))


def small():
    for a, b, c, x in product(range(5), repeat=4):
        pred = max(n for n in range(a+b+c+x+1) if admissible(n, a, b, c))
        ok(pred == brute(a, b, c, x), (a, b, c, x))
    return 625


def audit(home, first):
    fixed = {}
    with (home/"locked/calls.csv").open() as f:
        for r in csv.DictReader(f):
            if r["age"] == "5":
                fixed[r["arm"], int(r["d"])] = r
    outcomes = defaultdict(dict)
    with (home/"updates.csv").open() as f:
        for row in csv.DictReader(f):
            arm, at, lag = row["arm"], int(row["d"]), int(row["wait"])
            ref = fixed[arm, at]
            entry = at+lag*60000
            x, y = first(entry)[1], first(entry+1800000)[1]
            for menu in ("original", "update", "menu"):
                if menu == "original":
                    guesses = [ref["B"], ref["X"]]
                elif menu == "update":
                    guesses = [row["X10"], row["X11"]]
                else:
                    guesses = [row[k] for k in ("X00", "X01", "X10", "X11", "F1", "B1")]
                    guesses.extend((ref["B"], ref["fade"]))
                    if arm == "P":
                        guesses.append(ref["O"])
                result = bool(x and y) and any((y-x)*int(z) > 0 for z in guesses)
                outcomes[ref["window"], arm, menu, at][lag] = result
    table = defaultdict(Counter)
    for (w, arm, menu, at), z in outcomes.items():
        table[w, arm, menu][(z[2], z[5])] += 1
    ok(len(table) == 12, "bound groups")
    with (home/"limits.csv").open() as f:
        for r in csv.DictReader(f):
            k = r["window"], r["arm"], r["menu"]
            z = table.pop(k)
            a, b, c, x = z[1, 1], z[1, 0], z[0, 1], z[0, 0]
            n = a+b+c+x
            target = 600 if k[0] == "primary" else 120
            minimum = (7*n+9)//10
            best = max(l for l in range(n+1) if admissible(l, a, b, c))
            for col, value in dict(n=n, need=minimum, max2=a+b, max5=a+c, both=a,
                                   only2=b, only5=c, neither=x, target=target, after_deletion=best,
                                   further2=max(0, minimum-a-b), further5=max(0, minimum-a-c),
                                   possible=int(best >= target)).items():
                ok(int(r[col]) == value, (k, col))
            if n >= target:
                attainable = [num for num in range(target+1) if
                              num <= a or (num-a <= min(b, c) and a+2*(num-a) <= target)]
                ok(int(r["retained_ceiling"]) == max(attainable), "target")
            else:
                ok(not r["retained_ceiling"], "too few slots")
    ok(not table, "complete")
    return dict(groups=12, slots=len(fixed), enumeration_cases=small(), errors=0)


if __name__ == "__main__":
    result = audit(HERE, prices())
    with Path(sys.argv[1]).open("x") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")
    print(result)
