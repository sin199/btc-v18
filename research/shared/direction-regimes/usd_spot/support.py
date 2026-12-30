"""Rescore old candidate timestamps without opening any forward outcomes."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock import clock, model
from margin_clock.common import check, save, digest
from .forecast import (CUTS, START, M, ROOT, HERE, GROUPS, last_active, quotes, stack, data)

FIRST = ROOT/"index_gap/rank-lock/decisions.csv.gz"
OTHERS = ["B", "fade", "Match", "USD", "Raw", "FX", "Local", "Week", "Slow"]


def labels(d, b, xt, idx, u, p, s, last, f):
    sc = model.score(xt, f["X"])
    result = dict(X=np.sign(sc), B=np.sign(model.score(b, f["B"])), fade=-np.sign(b[:, 3]).astype(int),
                  strength=np.abs(sc))
    for lag, tags in GROUPS.items():
        ok, val, _ = quotes(p, s, u, last, idx, lag)
        if lag == 0:
            result["source_0"] = ok.astype(int)
        for name in tags:
            score = sc.copy()
            score[ok] = model.score(np.column_stack((xt[ok], val[name])), f[name])
            result[name] = np.sign(score)
            if name == "USD":
                result["movement"] = np.abs(sc-score)
    return d.assign(**result)


def run(bars, source, archive, output):
    p, s, m, u = data(bars, source, archive)
    raw = pd.read_csv(FIRST, usecols=["t", "window", "passed"])
    raw["d"] = raw.t+M
    check(len(raw) == 183019 and raw.d.is_unique and raw.d.is_monotonic_increasing, "universe")
    check((raw.window == np.where(raw.d < CUTS[-2], "primary", "recent")).all(), "windows")
    decision = pd.read_csv(ROOT/"index_gap/chronology-lock/decisions.csv", usecols=["t", "arm", "kept"])
    keep = decision[(decision.arm == "P") & decision.kept.eq(1)].t
    roster = pd.read_csv(HERE/"lock/calls.csv").query("Swap==1")
    raw["kept"] = raw.t.isin(keep)
    raw["P"] = raw.d.isin(roster[roster.arm == "P"].d)
    raw["J"] = raw.d.isin(roster[roster.arm == "J"].d)
    check(raw.kept.sum() == 1701 and (raw.kept <= raw.passed).all() and (raw.P <= raw.kept).all() and
          raw.P.sum()+raw.J.sum() == len(roster), "membership")
    ids = (raw.d.to_numpy()-START)//M
    valid, quiet = clock.bitcoin(p, ids)
    ready, _ = clock.exposure(m, ids, 5)
    raw["eligible"] = valid & quiet & ready
    group = raw[raw.eligible]
    last = last_active(u)
    rows = []
    specs = json.loads((HERE/"lock/models.json").read_text())["blocks"]
    for k, end, coeff in zip(CUTS[:-1], CUTS[1:], specs, strict=True):
        part = group[(group.d >= k) & (group.d < end)]
        check(k == coeff["block"], "frozen model")
        d = (part.d.to_numpy()-START)//M
        b, x = stack(p, m, d)
        rows.append(labels(part, b, x, d, u, p, s, last, coeff["fits"]))
    score = pd.concat(rows)
    check(score.d.equals(group.d), "all scored decisions")
    selected = score[score.P | score.J]
    cols = ["d", "X", *OTHERS, "source_0"]
    check(selected[cols].reset_index(drop=True).equals(roster[cols].reset_index(drop=True)), "all Swap calls")
    # Digest signs by timestamp for comparison to the alternate reconstruction.
    directions = score[cols].to_numpy(dtype="<i8")
    details = []
    for window in ["primary", "recent"]:
        v = raw[raw.window == window]
        stages = dict(all=v.t > 0, below=v.passed == 0, passed=v.passed == 1,
                      cooldown=v.kept, P=v.P, J=v.J)
        for key, chosen in stages.items():
            subset = v[chosen]
            x = score.loc[subset[subset.eligible].index]
            gaps = x[OTHERS].ne(x.X, axis=0)
            record = dict(window=window, stage=key, total=len(subset), valid=len(x),
                          missing=len(subset)-len(x), usable=int(x.source_0.sum()),
                          any=int(gaps.any(axis=1).sum()), **gaps.sum().to_dict(),
                          X_median_pp=x.strength.median()/1e6, shift_median_pp=x.movement.median()/1e6,
                          signs=digest(x[cols].to_numpy(dtype="<i8").tobytes()))
            details.append(record)
    save(pd.DataFrame(details), output)
    print("valid", len(score), "signs", digest(directions.tobytes()))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
