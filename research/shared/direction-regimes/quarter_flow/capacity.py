"""One common historical subset, two delivery clocks, no changes of direction.

Each integer is a number of alerts in a class of identical outcomes. The published
proof is a feasible count vector plus an upper bound verifiable without the solver.
"""
from collections import Counter
from fractions import Fraction
from math import lcm
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, linprog, milp

from margin_clock.common import check, save, write_json
from .flow import HERE, verify


def groups(prices, calls, rule):
    data = prices.merge(calls[["d", rule]].rename(columns={rule: "pred"}), on="d", validate="many_to_one")
    check(len(data) == len(prices) == len(calls)*2 and data.pred.abs().eq(1).all(), "decision population")
    check(data.enrolled.eq(data.side_exact.ne(0)).all() and data.actual.abs().eq(1).all(), "path population")
    data["coded_first"] = data.pred*data.side_exact
    data["coded_end"] = data.pred*data.actual
    vals = data.pivot(index=["d", "pred"], columns="minutes", values=["coded_first", "coded_end"])
    check(not vals.isna().any().any() and list(vals.columns) ==
          [(k, m) for k in ("coded_first", "coded_end") for m in (2, 5)], "joint outcomes")
    return vals


def multipliers(weights):
    v = [Fraction(float(x)).limit_denominator(100000) for x in weights]
    scale = lcm(*(f.denominator for f in v))
    return scale, [int(f*scale) for f in v]


def prove(constraints, target, lo, hi, best):
    # Every feasible y has count <= count + lambda @ (A y - b).
    # If a relaxation is loose, partition on one integer. Each leaf is
    # a proof on a complete, disjoint sub-box, with integer arithmetic.
    A, b = constraints, target
    box = np.column_stack([lo, hi])
    r = linprog(-np.ones(len(lo)), A_ub=-A, b_ub=-b, bounds=box, method="highs")
    if r.status == 2:
        # Find nonnegative weights with max lambda @ (A y - b) < 0 over this box.
        m, n = A.shape
        obj = np.r_[b-A @ lo, lo-hi]
        alt = linprog(-obj, A_ub=np.vstack([np.c_[A.T, -np.eye(n)], obj*-1]), b_ub=np.r_[np.zeros(n), -1],
                      bounds=[(0, 1e6)]*m+[(0, 1e8)]*n, method="highs")
        check(alt.success, "infeasibility certificate")
        _, w = multipliers(alt.x[:m])
        factor = 0
    else:
        check(r.success, "upper bound solve")
        factor, w = multipliers(-r.ineqlin.marginals)
    check(min(w) >= 0, "dual weight")
    coeff = factor+np.asarray(w, dtype=object) @ A
    cap = int(sum(max(v*int(a), v*int(z)) for v, a, z in zip(coeff, lo, hi, strict=True))
              - np.asarray(w, dtype=object) @ b)
    if cap < (best+1)*factor:
        return dict(unit=factor, weights=w)
    check(r.success, "infeasible dual")
    split = int(np.argmax(abs(r.x-np.rint(r.x))))
    k = int(np.floor(r.x[split]))
    check(lo[split] <= k < hi[split], "branch")
    top, bottom = hi.copy(), lo.copy()
    top[split], bottom[split] = k, k+1
    return dict(index=split, at=k, lower=prove(A, b, lo, top, best), upper=prove(A, b, bottom, hi, best))


def optimize(rows, metric):
    counts = Counter(tuple(map(int, row)) for row in rows)
    codes = np.array(sorted(counts), dtype=int)
    qty = np.array([counts[tuple(x)] for x in codes], dtype=int)
    terms = {"first": [0, 1], "end": [2, 3], "joint": [0, 1, 2, 3]}[metric]
    sub = codes[:, terms].T
    a = np.where(sub > 0, 3, np.where(sub < 0, -7, 0))
    A = np.vstack([a, sub != 0]).astype(int)
    b = np.r_[np.zeros(len(terms), dtype=int), np.ones(len(terms), dtype=int)]
    z = np.zeros(len(qty), dtype=int)
    r = milp(c=-np.ones(len(qty)), integrality=np.ones(len(qty)), bounds=Bounds(z, qty),
             constraints=LinearConstraint(A, b, np.inf), options={"mip_rel_gap": 0.0})
    check(r.success, "nonempty solution")
    y = np.rint(r.x).astype(int)
    check(((y >= 0) & (y <= qty)).all() and (A @ y >= b).all(), "feasible solution")
    best = int(y.sum())
    result = dict(total=len(rows), ceiling=best)
    for i, name in enumerate(("first2", "first5", "end2", "end5")):
        result[name+"_n"] = int(y[codes[:, i] != 0].sum())
        result[name+"_ok"] = int(y[codes[:, i] > 0].sum())
    proof = dict(outcomes=codes.tolist(), available=qty.tolist(), kept=y.tolist(),
                 certificate=prove(A, b, z, qty, best))
    return result, proof


def run(dest):
    verify("ORIGIN", "LOCK", "EXACT", "LIMITS", "CAPACITY")
    prices = pd.read_csv(HERE/"exact/times.csv.gz").query("clock == 'Q'")
    calls = pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'")
    family, details, proofs = [], [], []
    for period, months in (("primary", 30), ("recent", 6)):
        for rule in ("First", "Base"):
            a = groups(prices[prices.window == period], calls[calls.window == period], rule)
            for metric in ("first", "end", "joint"):
                meta = dict(window=period, rule=rule, metric=metric)
                combined = Counter()
                for sign, side in [(1, "long"), (-1, "short")]:
                    result, proof = optimize(a.xs(sign, level="pred").to_numpy(), metric)
                    details.append(dict(**meta, side=side, **result))
                    proofs.append(dict(**meta, side=side, **proof))
                    combined.update(result)
                family.append(dict(**meta, months=months, target=20*months, **combined,
                                   ceiling_per_month=combined["ceiling"]/months,
                                   below=20*months-combined["ceiling"]))
    dest.mkdir()
    save(pd.DataFrame(family), dest/"ceiling.csv")
    save(pd.DataFrame(details), dest/"sides.csv")
    write_json(dest/"proof.json", proofs)
    print(pd.DataFrame(family)[["window", "rule", "metric", "target", "ceiling", "below"]].to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
