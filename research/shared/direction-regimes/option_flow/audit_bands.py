"""Rebuild paired intervals from individual calls with a month multiplicity matrix."""
from pathlib import Path
from math import floor
import sys

import numpy as np

from .common import HERE, ensure, verify, write_json
from .portable import LABELS, ledger, compare, rowset


def percentile(values, num, den=80):
    ordered = sorted(values)
    idx = (len(ordered)-1)*num/den
    k = floor(idx)
    a = idx-k
    return float(ordered[k]+a*(ordered[k+1]-ordered[k]))


def replay(block):
    names = [s for s in LABELS if s != "Agree"]
    months = sorted(set(r["month"] for r in block))
    n = len(months)
    ensure(n == 12, "12 primary months")
    bits = np.zeros((n, len(names)+1), dtype=np.int64)
    for r in block:
        if r["side"]:
            i = months.index(r["month"])
            bits[i, -1] += 1
            for j, side in enumerate(names):
                bits[i, j] += r[side] == r["side"]
    rng = np.random.Generator(np.random.PCG64(30122621))
    draws = rng.choice(np.arange(n), size=(20_000, n), replace=True)
    weights = np.array([np.bincount(row, minlength=n) for row in draws])
    buckets = weights @ bits
    overall = bits.sum(axis=0)
    best = overall[1:-1].max()
    label = "|".join(x for j, x in enumerate(names) if j and overall[j] == best)
    detail = {}
    for item in ("Control", "Base", "best"):
        denom = buckets[:, -1]
        if item == "best":
            obs, scores = best, buckets[:, 1:-1].max(axis=1)
        else:
            j = names.index(item)
            obs, scores = overall[j], buckets[:, j]
        values = (buckets[:, 0]-scores)/denom
        detail[item] = dict(winner=label if item == "best" else item, new_ok=int(overall[0]),
                            old_ok=int(obs), n=int(overall[-1]), delta=float((overall[0]-obs)/overall[-1]),
                            low=percentile(values, 1), high=percentile(values, 79))
    return detail


def run(out):
    verify("ORIGIN", "LOCK", "RESULT", "AUDIT_CODE")
    groups, _ = ledger()
    keys = ["window", "clock", "minutes", "target"]
    data = rowset(HERE/"results/intervals.csv", keys)
    for lag in (2, 5):
        for method, row in replay(groups["primary", "P", lag]).items():
            compare(data.pop(("primary", "P", str(lag), method)), row, keys)
    ensure(not data, "extra intervals")
    result = dict(clocks=2, resamples_per_clock=20000, repicked_best=True, intervals=6, errors=0)
    write_json(out, result)
    print(result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
