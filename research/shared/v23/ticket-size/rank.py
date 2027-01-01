"""Post-result upper bound only. Never emits a threshold or an optimized alert."""
import hashlib
from fractions import Fraction
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import check
from score import locked


def frontier(scores, truth, original, fixed=False):
    """For each retained size, keep all non-dominated (fast, slow) pairs."""
    n = len(scores)
    check(truth.shape == (n, 2) and np.isfinite(scores).all(), "missing result")
    check(original in (-1, 1) and np.isin(truth, [-1, 0, 1]).all(), "sign")
    if fixed:
        return {n: [tuple(map(int, (truth == original).sum(axis=0)))]}
    if n == 0:
        return {0: [(0, 0)]}
    order = np.argsort(scores, kind="stable")
    y = truth[order]
    cuts = np.r_[0, np.flatnonzero(np.diff(scores[order]))+1, n]
    keep = np.vstack([[0, 0], np.cumsum(y == original, axis=0)])
    reverse = np.vstack([np.cumsum(y[::-1] == -original, axis=0)[::-1], [0, 0]])
    # Exhaustive score boundaries. For the same fast count, only the best slow count matters.
    slow = np.full((n+1, n+1), -1, dtype=np.int32)
    for index, low in enumerate(cuts):
        high = cuts[index:]
        fast_count, slow_count = (keep[low]+reverse[high]).T
        np.maximum.at(slow, (n+low-high, fast_count), slow_count)
    result = {}
    for k, line in enumerate(slow):
        candidates = []
        best = -1
        for fast in range(k, -1, -1):
            if line[fast] > best:
                best = int(line[fast])
                candidates.append((fast, best))
        if candidates:
            result[k] = candidates
    return result


def limits(short, long, floors):
    # Combining independent side policies adds counts, not percentages.
    best = {}
    for ks, shorts in short.items():
        for kl, longs in long.items():
            n = ks+kl
            if n < min(floors):
                continue
            worst, total = best.get(n, (-1, -1))
            for a, b in shorts:
                for c, d in longs:
                    worst = max(worst, min(a+c, b+d))
                    total = max(total, a+b+c+d)
            best[n] = worst, total
    for floor in floors:
        rate, n = max((Fraction(v, k), k) for k, (v, _) in best.items() if k >= floor)
        upper = max(Fraction(v, 2*k) for k, (_, v) in best.items() if k >= floor)
        check(rate <= upper <= 1, "score bound")
        yield dict(floor=floor, n=n, hits=best[n][0], rate=float(rate), upper=float(upper))


def main(folder, dest):
    root = Path(__file__).resolve().parent
    q = locked(folder)
    path = folder/"paths.csv"
    manifest = (root/"RESULTS.sha256").read_text().splitlines()
    check(hashlib.sha256(path.read_bytes()).hexdigest()+"  out/paths.csv" in manifest,
          "price lock")
    paths = pd.read_csv(path)
    truth = paths[paths.model == "A"].pivot(index="t", columns="lag", values="actual")
    check(np.array_equal(truth.index, q.t) and not q.fallback.any(), "incomplete pairs")
    y = truth[[2, 5]].to_numpy()
    short = q.A.to_numpy() == -1
    rows = []
    for name, x in (("P", q.p_score), ("N", q.n_score)):
        s = x.to_numpy()
        a = frontier(s[short], y[short], -1)
        for scope in ("short", "both"):
            b = frontier(s[~short], y[~short], 1, fixed=scope == "short")
            for row in limits(a, b, (360, 497)):
                rows.append(dict(score=name, scope=scope, **row))
    pd.DataFrame(rows).to_csv(dest, mode="x", index=False, lineterminator="\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
