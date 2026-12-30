"""Historical impossibility checks. Never select a list of alerts for use in a strategy."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from margin_clock.common import save, check
from .forecast import HERE, verify
from .grade import load, CALENDARS, RANGES

DOLLAR = ["X", "Match", "USD", "FX", "Raw", "Slow", "Week", "Local"]
MENUS = dict(X=["X"], pair=["X", "USD"], prior=["X", "B"], dollar=DOLLAR,
             plus_B=[*DOLLAR, "B"], plus_fade=[*DOLLAR, "B", "fade"], free=["Long", "Short"])
PAIRS = [("X", "Match"), ("Match", "USD"), ("X", "USD"), ("FX", "USD"),
         ("Raw", "USD"), ("Local", "USD"), ("USD", "Slow")]


def marginal(all_alerts, quotes):
    rows = []
    for win in RANGES:
        for cal in CALENDARS:
            t = all_alerts[(all_alerts.window == win) & (all_alerts[cal] == 1)]
            for m in (2, 5):
                y = quotes[quotes.minutes == m].set_index("d").loc[t.d].actual.to_numpy()
                for a, b in PAIRS:
                    turn = t[a] != t[b]
                    right = t[b] == y
                    first = t.X != t.Match
                    both = turn & first
                    rows.append(dict(window=win, calendar=cal, minutes=m, old=a, new=b, n=len(t),
                                     changed=turn.sum(), fixed=(turn & right).sum(),
                                     spoiled=(turn & ~right).sum(), delta=2*(turn & right).sum()-turn.sum(),
                                     overlap_X_Match=both.sum(), J=(turn & t.arm.eq("J")).sum(),
                                     P=(turn & t.arm.eq("P")).sum()))
    return pd.DataFrame(rows)


def optimize(groups, target):
    types = list(groups)
    # Each cell has two non-negative variables, one per chosen direction.
    capacity = np.array([groups[g] for g in types])
    fixed = np.repeat([not k[1] for k in types], 2)
    same = np.repeat([k[0] for k in types], 2) == np.tile([1, -1], len(types))
    active = ~fixed | same
    matrix = np.eye(len(types), dtype=int).repeat(2, axis=1)
    cons = [LinearConstraint(matrix, 0, capacity)]
    both = np.ones(len(same), int)
    for side in (1, -1):
        sent = (np.tile([1, -1], len(types)) == side).astype(int)
        cons.append(LinearConstraint(sent, 100, np.inf))
        for j in (2, 3):
            correct = np.repeat([int(k[j] == side) for k in types], 2)*sent
            cons.append(LinearConstraint(10*correct-7*sent, 0, np.inf))
    if target:
        cons.append(LinearConstraint(both, target, target))
    obj = (~same).astype(int) if target else -both
    sol = milp(obj, integrality=both, bounds=Bounds(0, active*capacity.repeat(2)), constraints=cons,
               options=dict(mip_rel_gap=0.))
    if sol.status == 2:
        return None, []
    check(sol.success and sol.mip_gap < 1e-8, ("optimizer", sol.status))
    n = np.rint(sol.x).astype(int)
    check(np.abs(sol.x-n).max() < 1e-6 and (n >= 0).all(), "integer certificate")
    for constraint in cons:
        value = constraint.A@n
        check((constraint.lb <= value).all() and (value <= constraint.ub).all(), "feasible")
    check((n[~active] == 0).all(), "permitted signs")
    details = [dict(X=x, flexible=int(diff), at2=a, at5=b, available=groups[x, diff, a, b],
                    long=n[2*j], short=n[2*j+1]) for j, (x, diff, a, b) in enumerate(types)]
    return int(n[~same].sum() if target else n.sum()), details


def best_fee(x, flexible, k, seconds):
    rate = []
    for frame in seconds:
        before = (frame.move-frame.fee).to_numpy()
        rate.append(np.where(flexible, np.abs(before), before*x)-k*frame.turnover.to_numpy())
    joint = (rate[0]+rate[1])/2.
    # Flexible rows above could otherwise use two different signs.
    a = np.mean([(df.move-df.fee).to_numpy() for df in seconds], axis=0)
    cost = k*np.mean([df.turnover.to_numpy() for df in seconds], axis=0)
    bound = np.where(flexible, np.abs(a), a*x)-cost
    check((bound <= joint+1e-9).all(), "fixed choices")
    top = lambda v: np.sort(v)[-600:].mean()
    return dict(early=top(rate[0]), late=top(rate[1]), shared_upper=top(bound))


def frontier(calls, raw):
    rows, witness, fees = [], [], []
    for calendar in CALENDARS:
        t = calls[calls.window.eq("primary") & calls[calendar].eq(1)]
        check(len(t) == 725, "budget")
        x = t.X.to_numpy()
        q = [raw[raw.minutes.eq(m)].set_index("d").loc[t.d] for m in (2, 5)]
        a, b = (z.actual.to_numpy() for z in q)
        check((np.abs(a) == 1).all() and (np.abs(b) == 1).all(), "nonzero endpoints")
        for label, variants in MENUS.items():
            mask = t[variants].to_numpy()
            can = (mask != x[:, None]).any(axis=1)
            check(np.isin(mask, [-1, 1]).all() and (mask == x[:, None]).any(axis=1).all(), "menu")
            groups = Counter(zip(x, can, a, b, strict=True))
            meta = dict(calendar=calendar, menu=label)
            facts = dict(**meta, flexible=can.sum(), upper2=(can | (x == a)).sum(),
                         upper5=(can | (x == b)).sum())
            for target, key in [(0, "capacity"), (600, "flips600"), (725, "flips725")]:
                facts[key], details = optimize(groups, target)
                for cell in details:
                    witness.append(dict(**meta, task=key, **cell))
            rows.append(facts)
            for costs in (7, 15):
                fees.append(dict(**meta, each_bp=costs, **best_fee(x, can, costs, q)))
    return pd.DataFrame(rows), pd.DataFrame(witness), pd.DataFrame(fees)


def run(output):
    verify("LOCK", "GRADING", "RESULTS", "FRONTIER_CODE")
    c, q = load()
    f, w, fees = frontier(c, q)
    output.mkdir()
    save(f, output/"capacity.csv")
    save(w, output/"certificate.csv")
    save(fees, output/"cost_bound.csv")
    save(marginal(c, q), output/"marginal.csv")
    print(f.to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
