"""Upper bound for hindsight thresholds. No selected cut, time or filtered forecast is exported."""
from fractions import Fraction
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import verify, HERE, check, save


def prefixes(strength, fast, slow):
    order = np.argsort(-strength)
    bins = strength[order]
    total = np.flatnonzero(np.r_[True, bins[1:] != bins[:-1], True]) if bins.size else np.array([0])
    wins = [np.r_[0, v[order].cumsum()][total] for v in (fast, slow)]
    return total, wins[0], wins[1]


def capacity(point):
    n, a, b = point
    return int(max(n[10*np.minimum(a, b) >= 7*n]))


def envelope(score, fast, slow, target):
    check(len(score) == len(fast) == len(slow) and target > 0, "input")
    parts = []
    for sign in (1, -1):
        keep = score*sign > 0
        parts.append(prefixes(score[keep]*sign, fast[keep] == sign, slow[keep] == sign))
    long, short = map(capacity, parts)
    n_neg, h2_neg, h5_neg = parts[1]
    support = len(score)+1
    best = np.full((2, support), -1, dtype="i8")
    for n, f, s in zip(*parts[0], strict=True):
        total = n+n_neg
        hit = np.minimum(f+h2_neg, s+h5_neg)
        best[0, total] = np.maximum(best[0, total], hit)
        if n >= 100:
            j = n_neg >= 100
            best[1, total[j]] = np.maximum(best[1, total[j]], hit[j])
    possible = np.flatnonzero(10*best[0] >= 7*np.arange(support))
    result = dict(signals=int((score != 0).sum()), target=target,
                  overall70=int(possible.max()), long70=long, short70=short, sides70=long+short)
    for i, label in enumerate(["ceiling", "with_support"]):
        peak = max((Fraction(int(best[i, n]), n) for n in range(target, support)
                    if best[i, n] >= 0), default=None)
        result[label+"_ratio"] = "" if peak is None else str(peak)
        result[label] = np.nan if peak is None else float(peak)
    return result


def evaluate(data):
    facts = []
    for (arm, window), rows in data[data.age == 5].groupby(["arm", "window"]):
        f, s = [rows[rows.wait == i].sort_values("d") for i in [2, 5]]
        check(f.d.is_unique and f.d.tolist() == s.d.tolist(), "paired decisions")
        for key in ("X", "B"):
            col = "score_"+key
            score = f[col].to_numpy(dtype=np.int64)
            check(np.array_equal(score, s[col]) and np.array_equal(np.sign(score), f[key]), "same score")
            result = envelope(score, f.actual.to_numpy(), s.actual.to_numpy(),
                              600 if window == "primary" else 120)
            facts.append(dict(window=window, arm=arm, method=key, n=len(f), **result))
    return pd.DataFrame(facts)


if __name__ == "__main__":
    verify("RECEIPTS", "FORECAST", "CUT_CODE")
    out = evaluate(pd.read_csv(HERE/"observations/ledger.csv.gz"))
    save(out, Path(sys.argv[1]))
    print(out.to_string(index=False))
