"""Reproduce A03 on the pinned archive. No network, no notifications."""
import argparse
from collections import defaultdict
from pathlib import Path
from model import (A02, BASE, NEW, FOLDS, design, predict, snapshot, measure,
                   opportunities, summary, weight_matrix, write)
from reaction import compare
from score import events
import numpy as np
import pandas as pd


def paired(market, logs, weights):
    a, e = logs["A03"]
    old, ref = logs["Neutral"]
    flow = logs["Flow"][1]
    assert e.e.equals(flow.e) and e.e.equals(ref.e)
    day = e.day.to_numpy()-275
    diff = e.early.astype(int)-flow.early.astype(int)
    denom = weights @ np.bincount(day, minlength=90)
    num = weights @ np.bincount(day, weights=diff, minlength=90)
    delta = num[denom > 0]/denom[denom > 0]
    lo, hi = np.quantile(delta, [0.0125, 0.9875])
    flags = dict(added_value=len(delta) >= 9900 and lo > 0, timing=e.early.sum() > ref.early.sum(),
                 coverage=e.hit.sum() >= ref.hit.sum(), volume=len(a) <= 1.05*len(old),
                 count=(~a.hit).sum() <= (~old.hit).sum(), rate=(~a.hit).mean() <= (~old.hit).mean())
    return dict(market=market, early_delta=diff.mean(), lo=lo, hi=hi, valid=len(delta), **flags,
                alert_gate=all(flags.values()), net_positive=a.net_bp.mean() > 0)


def main(dest):
    if dest.exists():
        raise FileExistsError("Use a new output directory")
    tables = defaultdict(list)
    weights = weight_matrix()
    ref = pd.read_csv(A02/"results/decisions.csv.gz", float_precision="round_trip")
    for market in ("bn", "okx"):
        b, _, mask, _ = snapshot(market)
        blocks, level, borders = design(b, market)
        trace, folds = predict(b, market, mask, ref, blocks)
        tables["folds"].extend(folds)
        tables["decisions"].append(trace)
        tape, stats = compare(b, market, trace.i, level, borders)
        tables["breaks"].append(tape)
        tables["reaction"].extend(stats)
        universe = events(b)
        universe["possible"], universe["usable"] = opportunities(b, universe, trace.i)
        logs = {}
        for m in BASE + NEW:
            a, e = measure(market, m, b, trace, universe)
            logs[m] = a, e
            tables["alerts"].append(a)
            tables["events"].append(e)
            for side in (0, 1, -1):
                aa = a if not side else a[a.s == side]
                ee = e if not side else e[e.d == side]
                tags = dict(market=market, method=m, side=side)
                tables["summary"].append(dict(**tags, **summary(aa, ee)))
                for seg in FOLDS:
                    x, y = aa[aa.day.between(seg, seg+29)], ee[ee.day.between(seg, seg+29)]
                    tables["segments"].append(dict(**tags, seg=seg, **summary(x, y)))
        tables["paired"].append(paired(market, logs, weights))
        early = logs["A03"][1].early
        for m in BASE + NEW[:-1]:
            other = logs[m][1].early
            tables["overlap"].append(dict(market=market, baseline=m, both=(early & other).sum(),
                added=(early & ~other).sum(), lost=(~early & other).sum(), neither=(~early & ~other).sum()))
        for m in NEW:
            for reason, count in trace[m+"_why"].value_counts().items():
                tables["decisions_count"].append(dict(market=market, method=m, reason=reason, count=count))
        print(market, len(trace), "decisions", flush=True)
    write(dest, tables)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
