"""Post-result timing diagnostic, frozen direction matched within month and edge."""
from pathlib import Path
from math import comb
import sys
import numpy as np
import pandas as pd
import check_paths
from data import CUT, EPOCH, M, bars, check, quotes, save
from events import observe
from score import locked


def exact(groups):
    # Each coefficient counts selections; integers throughout including percentiles.
    counts = [1]
    total = 1
    expected = 0.
    for N, K, n in groups:
        check(0 <= n <= N and 0 <= K <= N and N > 0, "population")
        weight = [comb(K,k)*comb(N-K,n-k) for k in range(n+1)]
        total *= comb(N,n)
        expected += n*K/N
        counts = np.convolve(np.array(counts,dtype=object),
                             np.array(weight,dtype=object)).tolist()
    check(sum(counts) == total, "normalization")
    mean = sum(k*v for k,v in enumerate(counts))/total
    check(abs(mean-expected) < 1e-9, "first moment")
    cumulative = 0
    lo = hi = None
    for k, count in enumerate(counts):
        cumulative += count
        if lo is None and cumulative*40 >= total:
            lo = k
        if cumulative*40 >= 39*total:
            hi = k
            break
    return mean, lo, hi


def all_receipts(folder, arc, out):
    q = locked(out)
    perp = bars(folder, "perp")
    market = quotes(arc, perp)
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    independent, _ = check_paths.read_market(folder, arc)
    original = pd.read_csv(out/"paths.csv")
    flags = ["hit", "ready", "use"]
    for d in (2, 5):
        z = observe(q, d, tape, market)
        z["hit"] = (q.a == z.actual).astype(int)
        z["use"] = (q.a == z.usable_side).astype(int)
        audit = []
        for u in q.itertuples():
            p = int(perp[(u.t-EPOCH)//M-1, 3])
            audit.append(check_paths.simulate(independent, u.t, u.a, p, u.H, u.L, d))
        check(np.array_equal(z[flags], pd.DataFrame(audit)[flags]), "independent paths")
        base = original[(original.model == "A") & (original.lag == d)]
        check(np.array_equal(z.loc[q.A == 1, ["t", *flags]], base[["t", *flags]]), "A mismatch")
        for flag in flags:
            q[f"{flag}_{d}"] = z[flag]
    for flag in flags:
        q[flag+"_both"] = q[flag+"_2"] * q[flag+"_5"]
    q["month"] = pd.to_datetime(q.t, unit="ms", utc=True).dt.strftime("%Y-%m")
    return q


def main(folder, arc, out):
    q = all_receipts(folder, arc, out)
    tables, summary = [], []
    for flag in ("hit", "ready", "use"):
        for lag in ("2", "5", "both"):
            groups, observed = [], 0
            for (month, side, edge), v in q.groupby(["month", "a", "e"]):
                f = v[flag+"_"+lag]
                N, K, n, actual = len(v), int(f.sum()), int(v.A.sum()), int((f*v.A).sum())
                tables.append(dict(month=month, side=side, edge=edge, metric=flag, lag=lag,
                                   population=N, successes=K, drawn=n, observed=actual))
                groups.append((N,K,n))
                observed += actual
            mean, lo, hi = exact(groups)
            summary.append(dict(metric=flag, lag=lag, n=q.A.sum(), observed=observed,
                                matched_expected=mean, low=lo, high=hi))
    save(pd.DataFrame(tables), out, "matched_cells")
    save(pd.DataFrame(summary), out, "matched")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
