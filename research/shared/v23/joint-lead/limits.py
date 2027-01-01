"""Retrospective limits. Select on outcomes only for optimistic impossibility tests."""
import hashlib
from pathlib import Path
import sys

import pandas as pd

from data import check, save


def best(counts, k):
    # Prefer every possible double hit. Balance the remaining single hits.
    both, fast, slow, _ = counts
    if sum(counts) < k:
        return -1
    return min(k, both+fast, both+slow, (k+both)//2)


def additions(counts, k, target):
    # Added alerts count inside k, so fewer than k originals may be kept.
    return next(i for i in range(k+1) if k-i <= sum(counts)
                and i+best(counts, k-i) >= target)


def minimum_unready(total, ready, k, target):
    # For a fixed number x of double hits we need r of EACH type of single.
    # After fulfilling those lower bounds, any remaining non-double is allowed.
    if best(total, k) < target:
        return -1
    ans = k+1
    for x in range(min(k, total[0])+1):
        r = max(0, target-x)
        if r > min(total[1:3]) or not 2*r <= k-x <= sum(total[1:]):
            continue
        forced = sum(max(0, r-v) for v in ready[1:3])
        outside = max(forced, k-x-sum(ready[1:]))
        ans = min(ans, max(0, x-ready[0])+outside)
    check(ans <= k, "no feasible ready allocation")
    return ans


def counts(q):
    hits = 2*q.hit2+q.hit5
    return tuple(int((hits == i).sum()) for i in (3, 2, 1, 0))


def main(out, dest):
    path = out/"paths.csv"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = Path(__file__).resolve().with_name("RESULTS.sha256")
    check(digest+"  out/paths.csv" in manifest.read_text().splitlines(), "changed paths")
    z = pd.read_csv(path)
    results, stale = [], []
    k, target = 480, 336
    for model in "APJMO":
        a = z[z.model == model]
        rows = a.pivot(index="t", columns="lag", values=["ready", "hit"])
        check(set(rows.columns.get_level_values(1)) == {2, 5}
              and rows.isin([0, 1]).all().all(), "invalid or absent outcome")
        rows.columns = [f"{name}{d}" for name, d in rows.columns]
        total = counts(rows)
        ready = counts(rows[(rows.ready2 == 1) & (rows.ready5 == 1)])
        for pool, vals in (("all", total), ("ready", ready)):
            n = sum(vals)
            max70 = max(i for i in range(n+1) if 10*best(vals, i) >= 7*i)
            results.append(dict(model=model, pool=pool, n=n, both=vals[0],
                                fast_only=vals[1], slow_only=vals[2], neither=vals[3],
                                best480=best(vals, k), max70=max70,
                                perfect_add=additions(vals, k, target)))
        stale.append(dict(model=model, min_unready=minimum_unready(total, ready, k, target)))
    dest.mkdir()
    save(pd.DataFrame(results), dest, "limits")
    save(pd.DataFrame(stale), dest, "stale")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
