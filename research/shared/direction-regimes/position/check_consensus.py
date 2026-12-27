"""Verify the bound with integer flip counts on independent outcome bins."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from premium.files import check, dump, require_files
from first_move import train
from .source import ROOT, verify


def solve(groups):
    """One integer variable per bin, number of rows switched to the opposite sign."""
    support = list(groups)
    capacity = np.asarray([groups[k] for k in support])
    old, can, f, s = np.asarray(support).T
    fixed = (can == 0).astype(int)
    n = capacity.sum()

    def contribution(condition):
        # Affine count if 'condition' is true under the unchanged sign.
        return int(capacity @ condition), 1-2*condition.astype(int)


    def solve_integer(obj, upper, constraints):
        design, lower = zip(*constraints, strict=True)
        opt = milp(c=obj, bounds=Bounds(0, upper), integrality=np.ones(len(obj)),
                   constraints=LinearConstraint(np.stack(design), lower, np.inf),
                   options={"mip_rel_gap": 0.})
        check(opt.success and opt.status == 0 and opt.mip_gap == 0., "exact optimum")
        x = opt.x.round().astype(int)
        check(np.all(x >= 0) and np.all(x <= upper) and np.all(np.stack(design) @ x >= lower)
              and abs(opt.fun - obj @ x) < 1e-7, "integer witness")
        return int(obj @ x)

    joint, overall, by_side = [], [], []
    for sign in [-1, 1]:
        size, slope = contribution(old == sign)
        by_side.append((slope, 100-size))
    for y in (f, s):
        current, slope = contribution(old == y)
        overall.append((10*slope, 7*n-10*current))
        joint.append((np.r_[slope, -1], -current))
        for sign in [-1, 1]:
            # Only the bins with move y=sign can earn a correct call on this side.
            in_side = old == sign
            possible = (y == sign).astype(int)
            count = int(capacity @ (in_side * possible))
            c = (1 - 2*in_side.astype(int))*possible
            total, scale = contribution(in_side)
            by_side.append((10*c-7*scale, 7*total-10*count))
    best = -solve_integer(np.r_[0*fixed, -1], np.r_[capacity*can, n], joint)
    return best, solve_integer(fixed, capacity, overall), solve_integer(fixed, capacity, by_side)


def audit(dest):
    from collections import Counter

    verify("RESULTS", "LOCK", "CONSENSUS_PLAN", "CONSENSUS_RESULT")
    train.verify("LOCK")
    require_files("ARRIVAL_GRID")
    main = pd.read_csv(ROOT/"locked/votes.csv.gz").set_index("t")
    other = pd.read_csv(ROOT.parent/"first_move/locked/votes.csv.gz").set_index("t")
    votes = main.join(other[["E", "J"]], validate="1:1")
    ledger = pd.read_csv(ROOT/"results/ledger.csv.gz")
    primary = ledger[(ledger.window == "primary") & (ledger.model == "O")]
    observations = pd.read_csv(ROOT.parent/"premium/arrival/grid.csv.gz")
    seconds = pd.read_csv(ROOT/"consensus/seconds.csv.gz").set_index(["panel", "pool", "lag"]).sort_index()
    blocks = pd.read_csv(ROOT/"consensus/patterns.csv").set_index(["panel", "pool", "moves"])
    limits = pd.read_csv(ROOT/"consensus/bounds.csv")
    baseline = pd.read_csv(ROOT/"results/seconds.csv.gz")
    baseline = baseline[(baseline.window == "primary") & (baseline.model == "O")].set_index(["panel", "lag"])
    families = {"O", "OX", "OCMX", "OCMXLZ", "OEJ", "OCMXLZEJ"}
    check(len(limits)==12 and len(seconds)==2172 and len(blocks)==48 and
          set(zip(limits.panel, limits.pool))=={(k, s) for k in "HP" for s in families}, "coverage")
    for panel in ["H", "P"]:
        base = primary[primary.panel == panel]
        moves = base.assign(move=np.sign(base.end-base.entry)).pivot(index="t", columns="lag", values="move")
        p = votes.loc[moves.index]
        d = p.O
        grid = observations[observations.t.isin(moves.index)]
        gains = grid.pivot(index="t", columns="lag", values="end") - grid.pivot(index="t", columns="lag", values="entry")
        valid = grid.assign(valid=(grid.entry>0) & (grid.end>0)).pivot(index="t", columns="lag", values="valid")
        signed = np.sign(gains).where(valid, 0)
        check(d.index.equals(signed.index) and signed[[180, 360]].equals(moves) and
              moves.abs().eq(1).all().all(), "market bins")
        base_ok = signed.eq(d, axis=0).sum()
        check(np.array_equal(base_ok, baseline.loc[panel].sort_index().right), "original counts")
        for r in limits[limits.panel == panel].itertuples():
            free = p[list(r.pool)].nunique(axis=1) > 1
            bins = Counter(zip(d, free.astype(int), moves[180], moves[360], strict=True))
            for code in ["UU", "UD", "DU", "DD"]:
                x, y = tuple(1 if z == "U" else -1 for z in code)
                l, s = bins[1, 0, x, y], bins[-1, 0, x, y]
                variable = bins[1, 1, x, y] + bins[-1, 1, x, y]
                entry = blocks.loc[panel, r.pool, code]
                check((entry.n, entry.agree_long, entry.agree_short, entry.disputed) ==
                      (l+s+variable, l, s, variable), "pattern")
            check((r.n, r.disputed, r.unanimous, r.required, r.split) ==
                  (len(p), free.sum(), (~free).sum(), (7*len(p)+9)//10,
                   (free & (moves[180] != moves[360])).sum()), "inputs")
            opt = solve(bins)
            check(opt == (r.joint, r.outside_overall, r.outside_sides), (panel, r.pool, opt))
            possible = base_ok + signed.loc[free].eq(-d.loc[free], axis=0).sum()
            bound = min(opt[0], int(possible.min()))
            check(np.array_equal(possible, seconds.loc[(panel, r.pool)].sort_index().individual_upper)
                  and (r.max180, r.max360, r.seconds_upper) == (possible[180], possible[360], bound),
                  "per-second ceilings")
            np.testing.assert_allclose([r.rate, r.seconds_rate, r.relaxed_keep600],
                                       [r.joint/r.n, bound/r.n, min(1, r.joint/600)], atol=1e-12, rtol=0)
    out = dict(comparisons=len(limits), second_bounds=len(seconds), pattern_rows=len(blocks),
               integer_programs=len(limits)*3, all_optimal=True)
    dump(out, dest)
    print(out)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
