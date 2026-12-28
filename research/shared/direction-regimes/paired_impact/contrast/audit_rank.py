"""Scalar logits and brute prior counts, checked before looking at additional prices."""
from math import exp, fsum
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from onset_clock.audit_lock import decisions, CUTS, DAY, MIN
from ..independent import demand, output, verify_files, HOME

D = HOME / "early"


def verify(folder, dest):
    verify_files(D, "LOCK")
    weights = json.loads((D / "model/weights.json").read_text())
    table = np.load(D / "model/visible.npy", allow_pickle=False)
    freeze = pd.read_csv(D / "locked/candidates.csv.gz")
    data = pd.read_csv(folder / "ranks.csv.gz", float_precision="round_trip")
    demand(len(data) == len(freeze) == 25103 and data.t.is_unique, "length")
    for field in freeze:
        if field in data:
            demand(data[field].equals(freeze[field]), field)
    last = 0
    audited = 0
    for lo, hi, item in zip(CUTS[:-1], CUTS[1:], weights["fits"], strict=True):
        w = item["model"]
        demand(lo == item["block"], "cut")
        limit = CUTS[-1] if lo == CUTS[-2] else CUTS[-2]
        ts = table["t"]
        idx = np.flatnonzero((ts >= lo-120*DAY) & (ts < hi) & (ts+37*MIN <= limit))
        t = ts[idx]
        result = []
        for row in table[idx]:
            f = [1.] + [max(-4., min(4., (float(row[k])-m)/s)) for k,m,s in
                        zip(weights["features"], w["mean"], w["sd"], strict=True)]
            def predict(side):
                z = fsum(a*b for a,b in zip(f, w[side], strict=True))
                return 1/(1+exp(-z))
            p, q = predict("up"), predict("down")
            value = 0 if round(1e8*(p-q)) == 0 else round(1e8*((p-q)/(p+q)))
            result.append((p, q, value))
        x = np.asarray(result)
        score = x[:,2].astype(np.int64)
        count, ge, status, last = decisions(t, score, lo, last)
        live = t >= lo
        chosen = data[data.block == lo]
        demand(np.array_equal(t[live], chosen.t), "prefix")
        np.testing.assert_allclose(x[live,:2], chosen[["up","down"]], atol=2e-14, rtol=0)
        for key, values in dict(prior_N=count, ge_N=ge, reason_N=status, score_N=score,
                                N=np.sign(score), take_N=status=="send").items():
            demand(np.array_equal(values[live], chosen[key]), (lo,key))
        audited += len(chosen)
    roster = pd.read_csv(folder / "roster.csv")
    pd.testing.assert_frame_equal(roster, data.loc[data.take_N | data.take_S | data.take_F,
                                  roster.columns].reset_index(drop=True), check_exact=True)
    demand((data.S == data.N).all() and audited == len(data), "same direction")
    rows = []
    for window,g in data.groupby("window"):
        group = lambda mask: set(g.loc[mask,"t"])
        a,b,c,d = [group(g["take_"+k]) for k in "NSFO"]
        rows.append(dict(window=window, candidates=len(g), over_one=sum(p+q>1 for p,q in zip(g.up,g.down)),
                         total=len(a), longs=len(a & group(g.N>0)), shorts=len(a & group(g.N<0)),
                         prior=len(b), common=len(a&b), removed=len(b-a), included=len(a-b),
                         with_F=len(a&c), fresh=len(a-b-c-d)))
    pd.testing.assert_frame_equal(pd.DataFrame(rows), pd.read_csv(folder/"counts.csv"), check_exact=True)
    output(dict(candidates=audited, sides=2*audited, roster=len(roster),
                added_quotes=int(sum(r["fresh"] for r in rows)), errors=0), dest)


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
