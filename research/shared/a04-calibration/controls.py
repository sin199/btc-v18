"""Prespecified follow-up to A04. All outputs are diagnostics."""
import argparse
from pathlib import Path
from collections import defaultdict
from itertools import groupby
import numpy as np
import pandas as pd
from calibration import sequential, paired_difference
from economics import decompose
from study import HERE, RANGES, observed, check


def stats(g):
    return dict(**decompose(g.gross_bp.to_numpy(), g.net_bp.to_numpy()),
                event=g.event.mean(), direction=g.right.mean(),
                unmatched=(~g.hit).sum(), early=g.early.sum())


def longest(values):
    return max((sum(1 for _ in part) for loss, part in groupby(values) if loss), default=0)


def streaks(s):
    last = -100
    keep = []
    for i in s.i:
        if i >= last+12:
            keep.append(i)
            last = i
    g = s[s.i.isin(keep)]
    assert (np.diff(g.i) >= 12).all()
    days = [[] for _ in range(90)]
    for i, value in zip(g.i, g.net_bp):
        days[i//288-275].append(value <= 0)
    rng = np.random.default_rng(190406)
    starts = rng.integers(0, 90, (10000, 13, 1))
    indices = ((starts+np.arange(7))%90).reshape(10000, -1)[:, :90]
    runs = [longest(v for j in row for v in days[j]) for row in indices]
    return keep, dict(**stats(g), actual=longest(g.net_bp <= 0),
                      median=np.median(runs), p95=np.quantile(runs, .95))


def main(output):
    check()
    results = defaultdict(list)
    read = lambda path: pd.read_csv(path, float_precision="round_trip")
    controls = read(HERE.parent/"w03-abstain/controls/predictions.csv.gz")
    baseline = read(HERE.parent/"a03-liquidity/results/alerts.csv")
    calls = read(HERE/"results/calls.csv")
    for k in ("bn", "okx"):
        raw, _ = observed(k)
        c = controls[controls.venue == k].sort_values("i")
        np.testing.assert_array_equal(c[["i","event"]], raw[["i","event"]])
        np.testing.assert_allclose(c.p_event, raw.p_event, atol=1e-12)
        raw["p_event"] = c.p_tree.to_numpy()
        r = sequential(raw)
        v = calls[calls.venue == k].copy().reset_index(drop=True)
        np.testing.assert_array_equal(v.i, r.i)
        v["tree"] = raw.loc[raw.i.isin(v.i), "p_event"].to_numpy()
        v["q_tree"], v["high_tree"] = r.q_event, r.high_event
        for phase in ("main", "earlier"):
            g = v[v.phase == phase]
            diag = paired_difference(g.assign(p_event=g.q_tree), *RANGES[phase])
            results["comparison"].append(dict(venue=k, phase=phase, n=len(g),
                tree=np.mean((g.q_tree-g.event.astype(int))**2),
                event=np.mean((g.q_event-g.event.astype(int))**2),
                delta=diag["delta"], lo=diag["lo"], hi=diag["hi"], valid=diag["valid"]))
            for name in ("tree", "event"):
                results["high"].append(dict(venue=k, phase=phase, method=name,
                                             **stats(g[g["high_"+name]])))
        base = baseline[(baseline.market == k) & baseline.method.isin(["Price","R15"])]
        v = v.join(base.pivot(index="i", columns="method", values="s"), on="i")
        v["agreement"] = (v.Price == v.s) & (v.R15 == v.s)
        m = v[v.phase == "main"]
        for name, g in (("all", m), ("three", m[m.agreement]), ("other", m[~m.agreement])):
            results["agreement"].append(dict(venue=k, group=name, **stats(g)))
        keep, run = streaks(m)
        results["streaks"].append(dict(venue=k, **run))
        v["nonoverlap"] = v.i.isin(keep)
        v.loc[v.phase != "main", ["agreement", "nonoverlap"]] = False
        results["detail"].extend(v[["venue","i","phase","tree","q_tree","high_tree",
            "Price","R15","s","agreement","nonoverlap"]].to_dict("records"))
    output.mkdir(exist_ok=False, parents=True)
    for name, rows in results.items():
        pd.DataFrame(rows).to_csv(output/(name+".csv"), index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    main(parser.parse_args().output)
