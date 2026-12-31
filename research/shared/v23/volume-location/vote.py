"""Diagnostic only. Compute limits for group-constant decisions without saving any rule."""
from fractions import Fraction
import hashlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd


def cells(sides, truth):
    if len(sides) != len(truth) or truth.shape != (len(sides), 2):
        raise ValueError("two outcomes required")
    if not np.isin(sides, [-1, 1]).all() or not np.isin(truth, [-1, 0, 1]).all():
        raise ValueError("invalid side or outcome")
    # Count correct long and short votes separately. Flat prices never earn credit.
    counts = []
    for pattern in np.unique(sides, axis=0):
        y = truth[(sides == pattern).all(axis=1)]
        counts.append((len(y), (y == 1).sum(axis=0), (y == -1).sum(axis=0)))
    return counts


def frontier(counts):
    total = sum(size for size, _, _ in counts)
    dp = np.full((total+1, total+1), -total-1, dtype=np.int32)
    dp[0, 0] = 0
    covered = 0
    for size, longs, shorts in counts:
        # Abstain leaves the table unchanged. Read a snapshot for both alternatives.
        end = covered+1
        before = dp[:end, :end].copy()
        for fast, slow in (longs, shorts):
            block = dp[size:size+end, fast:fast+end]
            np.maximum(block, before+slow, out=block)
        covered += size
    return np.minimum(dp, np.arange(total+1)).max(axis=1)


def answers(counts, floors):
    best = frontier(counts)
    # Dropping indivisibility and replacing min with average are both relaxations.
    rates = sorted((Fraction(int(max(a.sum(), b.sum())), 2*k)
                    for k, a, b in counts for _ in range(k)), reverse=True)
    for floor in floors:
        if not 1 <= floor <= len(rates):
            raise ValueError("infeasible frequency")
        rate, n = max((Fraction(int(best[k]), k), k)
                      for k in range(floor, len(best)) if best[k] >= 0)
        upper = sum(rates[:floor])/floor
        if rate > upper:
            raise ValueError("relaxation violated")
        yield dict(floor=floor, groups=len(counts), n=n, hits=best[n], rate=float(rate),
                   relaxed=float(upper))


def main(folder, dest):
    root = Path(__file__).resolve().parent
    for lock in ("LOCK", "RESULTS"):
        for row in (root / (lock+".sha256")).read_text().splitlines():
            sha, name = row.split()
            if hashlib.sha256((folder/Path(name).name).read_bytes()).hexdigest() != sha:
                raise ValueError(name)
    calls = pd.read_csv(folder/"calls.csv").set_index("t", verify_integrity=True)
    paths = pd.read_csv(folder/"paths.csv")
    pairs = paths[paths.model == "A"].pivot(index="t", columns="lag", values="actual")
    if len(calls) != 670 or not pairs.index.equals(calls.index):
        raise ValueError("incorrect samples")
    rows = []
    for pool in ("AUV", "ADUV", "ADUVG"):
        counts = cells(calls[list(pool)].to_numpy(), pairs[[2, 5]].to_numpy())
        for record in answers(counts, (480, 670)):
            rows.append(dict(pool=pool, **record))
    pd.DataFrame(rows).to_csv(dest, mode="x", index=False, lineterminator="\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
