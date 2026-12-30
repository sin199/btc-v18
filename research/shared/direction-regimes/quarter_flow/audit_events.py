"""Walk the wave catalog rather than the signal list to check missed and opposite alerts."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_source import HERE, ROOT, M, require, write
from .audit_market import agree


def cohorts(g):
    sample = {}
    q, p, old = [g[g.clock == name].sort_values("d") for name in ("Q", "P", "Old")]
    qlim, plim = Counter(q.month), Counter(p.month)
    for a, k in [(q, "Q"), (p, "P")]:
        sample[k] = a, "First"
        sample["Fresh"+k] = a[a.fresh.eq(1)], "First"
        paired = [sub.iloc[:min(qlim[key], plim[key])] for key, sub in a.groupby("month")]
        sample["Equal"+k] = pd.concat(paired), "First"
    sample.update(QBase=(q, "Base"), QClose=(q, "Close"), Old=(old, "X"))
    return sample


def mapped(t, g, key, lag):
    use = g[g[key] != 0]
    d = use.d.to_numpy()
    signs = use[key].to_numpy()
    require((np.diff(d) >= 60*M).all(), "unique wave")
    # Find the last reminder sufficiently early, with a left-inclusive 30 minute bound.
    i = np.searchsorted(d, t-(lag+5)*M, side="right")-1
    ok = (i >= 0) & (d[i] >= t-(lag+30)*M)
    return np.where(ok, d[i], 0), np.where(ok, signs[i], 0), signs


def run(dest):
    ledger = pd.read_csv(HERE/"results/joined.csv.gz")
    ref = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    counts = pd.read_csv(HERE/"reporting/waves.csv").set_index(["window", "minutes", "boundary", "arm", "side"])
    movement = pd.read_csv(HERE/"reporting/movement.csv").set_index(["window", "minutes", "boundary"])
    export = pd.read_csv(HERE/"reporting/events.csv.gz")
    total = cases = pairs = cells = 0
    for (w, m), data in ledger.groupby(["window", "minutes"]):
        events = ref[ref.window == w]
        sign, at = events.side.to_numpy(), events.anchor.to_numpy()
        models = cohorts(data)
        for tag, shift in [("start", 0), ("last", 59000)]:
            touch = events.touch.to_numpy()+shift
            rows = export[(export.window == w) & (export.minutes == m) & (export.boundary == tag)]
            if m <= 5:
                require(np.array_equal(events[["touch", "side", "anchor"]], rows[["touch", "side", "anchor"]]),
                        "wave order")
                total += len(rows)
            truth = {}
            for method, (g, key) in models.items():
                sent, called, all_sides = mapped(touch, g, key, m)
                if m <= 5:
                    require(np.array_equal(sent, rows[method+"_d"]) and
                            np.array_equal(called, rows[method+"_side"]), "matched events")
                truth[method] = called == sign
                cells += len(sign)
                for label, y in (("all", 0), ("up", 1), ("down", -1)):
                    mask = sign == y if y else np.ones_like(sign, dtype=bool)
                    n = mask.sum()
                    same = (called[mask] == sign[mask]).sum()
                    missed = (called[mask] == 0).sum()
                    prior = (mask & (called == sign) & (sent+m*M <= at)).sum()
                    budget = len(all_sides) if not y else (all_sides == y).sum()
                    expected = (budget, n, same, n-same, n-missed-same, missed, prior, same-prior)
                    r = counts.loc[(w, m, tag, method, label)]
                    require(tuple(r[k] for k in ("alerts", "events", "covered", "missed", "wrong", "silent",
                                                 "by_anchor", "after_anchor")) == expected, "coverage")
                    require(agree(r.per100, 100*same/budget if budget else None), "budget")
                    cases += 1
            for r in movement.sort_index().loc[[(w, m, tag)]].itertuples():
                x, y = truth[r.arm], truth[r.control]
                require((r.both, r.added, r.lost, r.missed_both) ==
                        ((x & y).sum(), (x & ~y).sum(), (~x & y).sum(), (~x & ~y).sum()), "coverage shifts")
                pairs += 1
    require((total, cases, pairs) == (len(export), len(counts), len(movement)), "complete panels")
    write(dest, dict(coverage_rows=cases, paired_rows=pairs, wave_cross_checks=cells,
                     exported_wave_rows=total, errors=0))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
