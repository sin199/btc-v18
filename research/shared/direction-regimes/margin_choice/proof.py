"""Exact pooled limits from locked calls and raw first-print table. Standard library only."""
from collections import Counter, defaultdict
from csv import DictReader
from hashlib import sha256
from itertools import combinations_with_replacement
import json
from pathlib import Path
import sys

from index_gap.chronology_quick import prices

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / "margin_clock"
TYPES = "ABCDE"
OUTCOMES = {
    "A": [(1, 1)], "B": [(1, 0)], "C": [(0, 1)],
    "D": [(1, 0), (0, 1)], "E": [(0, 0)],
}


def check(ok, context):
    if not ok:
        raise ValueError(context)


def category(allowed, fast, slow):
    if fast == slow and fast in allowed:
        return "A"
    if fast in allowed:
        return "D" if slow in allowed else "B"
    return "C" if slow in allowed else "E"


def cap(counts, n):
    a, b, c, d, e = counts
    check(0 <= n <= a + b + c + d + e, "invalid selection size")
    return min(n, a+b+d, a+c+d, (n+a)//2, a+(b+c+d)//2)


def need(n):
    return (7*n + 9)//10


def lower(counts, n):
    """Necessary number of outside choices, even if each could repair both lags."""
    a, b, c, d, _ = counts
    k = need(n)
    return max(0, k-a-b-d, k-a-c-d, 2*k-n-a, (2*k-2*a-b-c-d+1)//2)


def best_size(counts):
    return max(n for n in range(sum(counts)+1) if cap(counts, n) >= need(n))


def exhaust():
    # Enumerate all possible outcomes (skip / keep / choose direction) by exact
    # reachability, coalescing identical totals. Even replacements can repair at most 11.
    checked = layouts = 0
    for n in range(8):
        for layout in combinations_with_replacement(TYPES, n):
            counts = tuple(layout.count(ch) for ch in TYPES)
            states = {(0, 0, 0): 0}
            for ch in layout:
                new = dict(states)
                for (size, f, s), changes in states.items():
                    options = [(i, j, 0) for i, j in OUTCOMES[ch]] + [(1, 1, 1)]
                    for i, j, extra in options:
                        key = (size+1, f+i, s+j)
                        new[key] = min(new.get(key, n+1), changes+extra)
                states = new
            for take in range(n+1):
                hits = max(min(f, s) for (size, f, s), z in states.items() if size == take and z == 0)
                edits = min(z for (size, f, s), z in states.items() if size == take and min(f,s) >= need(take))
                check(cap(counts, take) == hits, (layout, take, hits))
                check(lower(counts, take) <= edits, (layout, take, edits))
                checked += 1
            layouts += 1
    return {"layouts": layouts, "selection_sizes_checked": checked}


def summarize(counts, goal, old):
    a, b, c, d, e = counts
    n = sum(counts)
    relaxed = (a+d, b, c, 0, e)
    for key, value in dict(n=n, target=goal, both=a+d, only2=b, only5=c, neither=e,
                           max2=a+b+d, max5=a+c+d, after_deletion=best_size(relaxed)).items():
        check(int(old[key]) == value, (key, old[key], value))
    result = dict(counts=dict(zip(TYPES, counts)), n=n, target=goal,
                  target_hits=need(goal), missing_slots=max(0, goal-n),
                  relaxed_max_keep=best_size(relaxed), single_max_keep=best_size(counts))
    if n < goal:
        check(not old["retained_ceiling"], "infeasible count should be blank")
        return result
    check(int(old["retained_ceiling"]) == cap(relaxed, goal), "relaxed target cap")
    result.update(relaxed_hits=cap(relaxed, goal), single_hits=cap(counts, goal),
                  deficit=max(0, need(goal)-cap(counts, goal)),
                  lower_at_target=lower(counts, goal),
                  lower_at_least_target=min(lower(counts, t) for t in range(goal, n+1)))
    return result


def run():
    for line in (HERE/"INPUTS.sha256").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        check(sha256((HERE/name).read_bytes()).hexdigest() == digest, name)
    tests = exhaust()
    first = prices()
    tables = defaultdict(Counter)
    seen = set()
    with (PARENT/"locked/calls.csv").open() as f:
        for row in DictReader(f):
            if row["age"] != "5":
                continue
            group = row["window"], row["arm"]
            t = int(row["d"])
            key = (group, t)
            check(key not in seen and t % 60_000 == 0, key)
            seen.add(key)
            sides = {int(row["B"]), int(row["X"])} - {0}
            check(sides and sides <= {-1, 1}, "unexpected direction")
            answers = []
            for lag in (2, 5):
                clock = t + lag*60_000
                x, y = first(clock)[1], first(clock+1_800_000)[1]
                answers.append((y > x)-(y < x) if x and y else 0)
            tables[group][category(sides, *answers)] += 1
    with (PARENT/"limits.csv").open() as f:
        old = {(r["window"], r["arm"]): r for r in DictReader(f) if r["menu"] == "original"}
    check(set(tables) == set(old) == {(w, a) for w in ("primary", "recent") for a in "PJ"}, "scope")
    output = {}
    for group, freq in sorted(tables.items()):
        goal = 600 if group[0] == "primary" else 120
        counts = tuple(freq[ch] for ch in TYPES)
        output["/".join(group)] = summarize(counts, goal, old[group])
    return dict(exhaustive=tests, calls=len(seen), groups=output)


if __name__ == "__main__":
    report = run()
    with Path(sys.argv[1]).open("x") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")
