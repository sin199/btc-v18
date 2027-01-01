"""Independent exact audit of the LC07 rank summary. No threshold output."""
import csv
import json
import sys
from decimal import Decimal
from fractions import Fraction
from itertools import groupby, product
from pathlib import Path

COUNT, MINIMUM = 497, 360
LAGS = (2, 5)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_table(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def sign(raw):
    x = Decimal(raw)
    require(x in (-1, 0, 1), "Unexpected direction")
    return int(x)


def read_tickets(out):
    observed = {}
    for row in read_table(out / "paths.csv"):
        if row["model"] != "A":
            continue
        lag = int(row["lag"])
        if lag in LAGS:
            key = row["t"], lag
            require(key not in observed, "Duplicate path")
            observed[key] = sign(row["actual"])
    data = []
    times = set()
    for row in read_table(out / "calls.csv"):
        t = row["t"]
        a = sign(row["A"])
        require(a and t not in times, "Invalid locked call")
        times.add(t)
        scores = {s: Decimal(row[s.lower() + "_score"]) for s in ("P", "N")}
        require(all(z.is_finite() for z in scores.values()), "Nonfinite score")
        data.append((a, scores, *(a * observed[t, lag] for lag in LAGS)))
    require(len(data) == COUNT and len(observed) == 2 * COUNT, "Unexpected input size")
    return data


def alternatives(rows, limit, fixed=False):
    """For each omission count and hit difference, keep the largest hit sum."""
    if fixed:
        a = sum(x == 1 for _, x, y in rows)
        b = sum(y == 1 for _, x, y in rows)
        return {0: {a-b: a+b}}
    groups = []
    for _, tied in groupby(sorted(rows), key=lambda row: row[0]):
        g = list(tied)
        groups.append((len(g), *(sum(r[i] == s for r in g)
                                 for s in (1, -1) for i in (1, 2))))
    # Start with everything flipped. Switch one tied group at a time to kept.
    left = sum(g[3] for g in groups)
    right = sum(g[4] for g in groups)
    result = {}
    for i in range(len(groups) + 1):
        x, y, omitted = left, right, 0
        # Move the drop/flip boundary one whole group at a time.
        for j in range(i, len(groups) + 1):
            bucket = result.setdefault(omitted, {})
            bucket[x-y] = max(bucket.get(x-y, -1), x+y)
            if j == len(groups):
                break
            size, _, _, fx, fy = groups[j]
            omitted += size
            if omitted > limit:
                break
            x -= fx
            y -= fy
        if i < len(groups):
            _, kx, ky, fx, fy = groups[i]
            left += kx - fx
            right += ky - fy
    return result


def by_size(longs, shorts, total, limit):
    # 2 min(x,y) = x+y - |x-y|. For every long bucket evaluate the
    # maximum of sum_long - |diff_long + d| for every possible short d.
    best = {}
    for dl, long_states in longs.items():
        v = [-2 * total - 1] * (2 * total + 1)
        for delta, value in long_states.items():
            v[total-delta] = value
        for j in range(1, len(v)):
            v[j] = max(v[j], v[j-1] - 1)
        for j in range(len(v)-2, -1, -1):
            v[j] = max(v[j], v[j+1] - 1)
        lmax = max(long_states.values())
        for ds, short_states in shorts.items():
            if dl + ds > limit:
                continue
            n = total - dl - ds
            twice = max(value + v[total+d] for d, value in short_states.items())
            require(twice % 2 == 0, "Inconsistent hit parity")
            summed = lmax + max(short_states.values())
            a, b = best.get(n, (-1, -1))
            best[n] = max(a, twice//2), max(b, summed)
    return best


def optimum(best, floor):
    valid = [(n, x, y) for n, (x, y) in best.items() if n >= floor]
    rate, n, hits = max((Fraction(x, n), n, x) for n, x, _ in valid)
    upper = max(Fraction(y, 2*n) for n, _, y in valid)
    return n, hits, rate, upper


def smoke_test():
    # Enumerate individual actions with a separate monotonicity and tie filter.
    for rows in ([(1,1,-1), (1,-1,-1), (2,-1,1), (3,1,1), (4,0,-1)],
                 [(0,1,1), (1,1,1), (2,1,1), (2,1,1), (3,1,1)]):
        total = len(rows)
        for fixed, split in product((True, False), range(total+1)):
            expected = {}
            for actions in product((1,0,-1), repeat=total):
                if fixed and any(x != 1 for x in actions[:split]):
                    continue
                if any(i != split and (actions[i-1] < actions[i] or
                         (rows[i-1][0] == rows[i][0] and actions[i-1] != actions[i]))
                       for i in range(1, total)):
                    continue
                n = total - actions.count(0)
                if not n:
                    continue
                x, y = (sum(a != 0 and a == r[k] for a, r in zip(actions, rows))
                        for k in (1,2))
                lo, hi = expected.get(n, (-1, -1))
                expected[n] = max(lo, min(x,y)), max(hi, x+y)
            limit = total-1
            actual = by_size(alternatives(rows[:split], limit, fixed),
                             alternatives(rows[split:], limit), total, limit)
            require(actual == expected, "Synthetic enumeration failed")
    require(optimum({1:(1,2), 2:(2,4)}, 1)[0] == 2, "Tie rule failed")


def audit(out, rank):
    data = read_tickets(out)
    expected = {}
    for score in ("P", "N"):
        def side(s):
            return [(scores[score], x, y) for a, scores, x, y in data if a == s]
        limit = COUNT - MINIMUM
        shorts = alternatives(side(-1), limit)
        for scope in ("short", "both"):
            longs = alternatives(side(1), limit, scope == "short")
            best = by_size(longs, shorts, COUNT, limit)
            for floor in (MINIMUM, COUNT):
                expected[score, scope, floor] = optimum(best, floor)
    report = []
    for row in read_table(rank):
        key = row["score"], row["scope"], int(row["floor"])
        require(key in expected, f"Duplicate or unexpected row {key}")
        n, hits, rate, upper = expected.pop(key)
        for col, value in (("n", n), ("hits", hits)):
            require(int(row[col]) == value, f"{key}: {col} differs, expected {value}")
        for col, value in (("rate", rate), ("upper", upper)):
            require(abs(Fraction(row[col])-value) <= Fraction(1,10**12),
                    f"{key}: {col} differs, expected {value}")
        report.append(dict(score=key[0], scope=key[1], floor=key[2], n=n,
                           hits=hits, rate=str(rate), upper=str(upper)))
    require(not expected, "Missing rank rows")
    return dict(ok=True, checked_rows=len(report), rows=report)


if __name__ == "__main__":
    out, rank, report = map(Path, sys.argv[1:])
    try:
        smoke_test()
        result = audit(out, rank)
    except Exception as exc:
        report.write_text(json.dumps(dict(ok=False, error=str(exc))) + "\n")
        raise
    report.write_text(json.dumps(result, indent=2) + "\n")
