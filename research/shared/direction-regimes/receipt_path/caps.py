"""Necessary historical ceilings. These functions cannot select signals or export a winning list."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from .schedule import HERE, read, save, verify, check

N, AT_LEAST = 600, 100
GOAL = 420
MENUS = ("X", "XB", "free")


def linear_minimum(groups, n=N, floor=AT_LEAST):
    # One variable for each aggregate origin, stable outcome, permission and retained side.
    keys = [(g, side) for g in sorted(groups) for side in (-1, 1) if g[0] == side or g[2]]
    cost = np.array([int(g[0] != s) for g, s in keys])
    rows = [[1]*len(keys)]
    lo, hi = [n], [n]
    for group, count in sorted(groups.items()):
        rows.append([int(group == g) for g, _ in keys])
        lo.append(0)
        hi.append(count)
    for side in (1, -1):
        rows += [[int(s == side) for g, s in keys],
                 [int(s == side)*(10*int(g[1] == s)-7) for g, s in keys]]
        lo += [floor, 0]
        hi += [n, 3*n]
    matrix = np.asarray(rows, dtype=np.int64)
    problem = LinearConstraint(matrix, lo, hi)
    answer = milp(cost, integrality=np.ones(len(cost)), bounds=Bounds(0, n), constraints=problem,
                  options={"mip_rel_gap": 0.0})
    if answer.status == 2:
        return None
    check(answer.success and answer.mip_gap < 1e-9, "integer convergence")
    result = np.rint(answer.x).astype(int)
    count = matrix@result
    check(np.all((0 <= result) & (result <= n)) and np.all((lo <= count) & (count <= hi)), "integer solution")
    check(abs(answer.fun-cost@result) < 1e-6, "objective")
    return int(cost@result)


def ceilings(sweep):
    with np.load(sweep/"common.npz", allow_pickle=False) as z:
        check(tuple(z["policies"]) == ("X", "Guard") and tuple(z["sides"]) == ("long", "short") and
              tuple(z["metrics"]) == ("issued", "right") and tuple(z["lag_range"]) == (120000, 300000) and
              z["windows"][0] == "primary", "common grid fields")
        grid, calendars = z["counts"][0, :, 0].astype(np.int64), z["calendars"]
    out, spans = [], []
    for c, data in zip(calendars, grid, strict=True):
        n, hits = data.sum(axis=0)
        check(n.min() >= N and np.array_equal(n, np.full_like(n, n[0])), "uncancelled denominator")
        cap = np.minimum(data[:, 0], 10*data[:, 1]//7)
        overall = np.minimum(n, 10*hits//7)
        by_side = np.where(cap.min(axis=0) >= AT_LEAST, cap.sum(axis=0), 0)
        check((by_side <= overall).all(), "side bound")
        for typ, at in (("fast", 0), ("slow", len(n)-1), ("best", int(hits.argmax())),
                        ("worst", int(hits.argmin())), ("most_with_sides", int(by_side.argmax()))):
            out.append(dict(calendar=c, scenario=typ, ms=at+120000, slots=n[at], hits=hits[at],
                            best_rate_with_600=min(N, hits[at])/N, new_correct_needed=max(0, GOAL-hits[at]),
                            long_hits=data[0, 1, at], short_hits=data[1, 1, at], max_at_70=overall[at],
                            max_long_at_70=cap[0, at], max_short_at_70=cap[1, at], max_with_sides=by_side[at]))
        spans.append(dict(calendar=c, clock_ms=len(n), fail_aggregate=int((hits < GOAL).sum()),
                          fail_with_sides=int((by_side < N).sum()), min_new_correct=max(0, GOAL-hits.max()),
                          max_new_correct=max(0, GOAL-hits.min()), fewest_at_70=int(by_side.min()),
                          most_at_70=int(by_side.max())))
    return out, spans


def robust(sweep):
    paths = [r for r in read(sweep/"paths.csv") if r["window"] == "primary"]
    with np.load(sweep/"seconds.npz", allow_pickle=False) as z:
        observed = {int(t): np.where((row[:, 1] > 0) & (row[:, 3] > 0),
                                     np.sign(row[:, 3]-row[:, 1]), 0)
                    for t, row in zip(z["d"], z["values"], strict=True)}
    out, cross = [], []
    for c in ("Wait", "Swap"):
        chosen = [r for r in paths if r[c] == "1"]
        x = np.array([int(r["X"]) for r in chosen])
        b = np.array([int(r["B"]) for r in chosen])
        ref = np.stack([observed[int(r["d"])] for r in chosen])
        ms = np.array([0 if not int(r["same_direction"]) else
                       int(r["X"])*(2*int(r["always"])-1) for r in chosen])
        def uniform(t):
            return np.where(t.min(axis=1) == t.max(axis=1), t[:, 0], 0)
        scopes = dict(ends=uniform(ref[:, [0, -1]]), seconds=uniform(ref), ms=ms)
        check(all(np.all((v == 0) | (v == u)) for v, u in ((ms, scopes["seconds"]), (scopes["seconds"], scopes["ends"]))),
              "nested stability")
        for mode, truth in scopes.items():
            for menu, can in (("X", x != x), ("XB", x != b), ("free", x == x)):
                keys = Counter(zip(x.tolist(), truth.tolist(), can.tolist(), strict=True))
                for (base, stable, flexible), size in sorted(keys.items()):
                    cross.append(dict(calendar=c, delays=mode, menu=menu, original=base,
                                      stable=stable, can_change=int(flexible), count=size))
                can_win = (truth != 0) & ((x == truth) | can)
                up = int((can_win & (truth > 0)).sum())
                down = int((can_win & (truth < 0)).sum())
                correct = int((truth == x).sum())
                cost = linear_minimum(keys)
                cap = min(N, up+down)
                needed = max(0, GOAL-correct)
                check(cost is None or (cap >= GOAL and cost >= needed), "relaxation")
                out.append(dict(calendar=c, delays=mode, menu=menu, n=len(x), stable_long=up, stable_short=down,
                                base_correct=correct, possible=up+down, ceiling=cap/N, require=GOAL,
                                min_changes_overall=needed if cap >= GOAL else "",
                                deficit=max(0, GOAL-cap), sides_feasible=int(cost is not None),
                                min_changes_with_sides="" if cost is None else cost))
    return out, cross


def run(sweep, dest):
    verify("PINS", "LOCK", "METHOD", "RULES", "EXTENSION")
    out, spans = ceilings(sweep)
    fixed, groups = robust(sweep)
    dest.mkdir()
    for name, data in (("scenarios", out), ("clock_limits", spans), ("fixed", fixed), ("groups", groups)):
        save(dest/(name+".csv"), data)
    print(spans)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
