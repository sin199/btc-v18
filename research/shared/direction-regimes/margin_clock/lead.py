"""Separate a late or absent opportunity from a wrong forecast. No holdout changes."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import HERE, check, save, verify

REASONS = ["missing", "prior", "no_touch", "too_fast", "tied", "faded", "silent", "wrong", "hit"]


def possible(n, k, a, b, c, d):
    m = max(0, k-a)
    return min(k, a)+2*m <= n and max(m-b, 0)+max(m-c, 0) <= d


def bound(fast, slow, target):
    p, q = fast != 0, slow != 0
    n = len(p)
    profile = [int(u.sum()) for u in (p & (fast == slow), p & ~q, ~p & q, p & (fast == -slow))]
    a, b, c, d = profile
    check(a+b+c+d == int((p | q).sum()), "paired eligibility")
    best = max(size for size in range(n+1) if possible(size, (7*size+9)//10, *profile))
    cap = None if target > n else max(k for k in range(target+1) if possible(target, k, *profile))
    return dict(n=n, same=a, only2=b, only5=c, opposed=d, neither=n-a-b-c-d, target=target,
                max_joint_hits=cap, max_retained=best)


def cause(t, name):
    # Eligibility itself has no dependence on which forecast is used.
    missing = (t.path == 0) | (t.priced == 0)
    reason = np.select([missing, t.pre >= 0, t["at"] < 0, t["at"] < 5, t.first_side == 0,
                        t.first_side != t.actual, t[name] == 0, t[name] != t.first_side],
                       REASONS[:-1], default="hit")
    good = np.isin(reason, REASONS[-3:])
    check(np.array_equal(good, (t.early*t.actual).eq(1)), "eligible lead")
    return reason, np.where(good, t.actual, 0)


def assess(book, summary):
    parts, paths, caps = [], [], []
    for (arm, window), z in book[book.age == 5].groupby(["arm", "window"]):
        pair = [z[z.wait == w].sort_values("d") for w in [2, 5]]
        check(pair[0].d.tolist() == pair[1].d.tolist(), "two views of the same reminders")
        for name in (["X", "B", "fade", "O"] if arm == "P" else ["X", "B", "fade"]):
            label = dict(window=window, arm=arm, method=name)
            states, eligible = [], []
            for w, sub in zip((2, 5), pair, strict=True):
                status, ideal = cause(sub, name)
                eligible.append(ideal)
                states.append(status)
                counts = {c: int((status == c).sum()) for c in REASONS}
                key = ((summary.age == 5) & (summary.window == window) & (summary.arm == arm) &
                       (summary.method == name) & (summary.wait == w) & (summary.side == "all"))
                base = summary.loc[key]
                check(len(base) == 1 and base.early_right.item() == counts["hit"]
                      and base.n.item() == sum(counts.values()) == len(sub), "lead summary")
                parts.append(dict(**label, wait=w, n=len(sub), eligible=int((ideal != 0).sum()), **counts))
            if name == "X":
                caps.append(dict(window=window, arm=arm,
                                 **bound(*eligible, 600 if window == "primary" else 120)))
            for first in REASONS:
                for second in REASONS:
                    n = int(((states[0] == first) & (states[1] == second)).sum())
                    paths.append(dict(**label, at_2=first, at_5=second, count=n))
    return pd.DataFrame(parts), pd.DataFrame(paths), pd.DataFrame(caps)


def run(out):
    verify("RECEIPTS", "RESULTS")
    book = pd.read_csv(HERE/"observations/ledger.csv.gz")
    summary = pd.read_csv(HERE/"results/summary.csv")
    parts, paths, caps = assess(book, summary)
    out.mkdir()
    for df, file in [(parts, "breakdown"), (paths, "transitions"), (caps, "timing")]:
        save(df, out/(file+".csv"))
    print(caps.to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
