"""Retain one opportunity per two candidates using no future scores or outcomes."""
from collections import deque
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import HERE, verify, save, check


def choose(scores):
    history = deque(maxlen=40)
    result, counts = [], []
    on_first = False
    for i, score in enumerate(scores):
        size = abs(int(score))
        above = sum(v >= size for v in history)
        if i % 2 == 0:
            on_first = size > 0 and (not history or 2*above < len(history))
            take = on_first
        else:
            take = not on_first
        result.append(int(take))
        counts.append(above)
        history.append(size)
    return np.asarray(result), counts


def prescreen(locked):
    out = []
    for (arm, window), frame in locked[locked.age == 5].groupby(["arm", "window"]):
        z = frame.sort_values("d").reset_index(drop=True)
        check(z.d.is_unique and z.month.str.startswith("20").all(), "issue order")
        seq = np.arange(len(z))
        table = z[["window", "month", "arm", "d", "score_X", "score_B", "X", "B", "fade", "O"]].copy()
        table["pair"] = seq//2+1
        table["first"] = 1-seq % 2
        table["second"] = seq % 2
        table["history"] = np.minimum(seq, 40)
        for variant in ("X", "B"):
            use, ge = choose(z["score_"+variant])
            table["ge_"+variant] = ge
            table["keep_"+variant] = use
            per = table.groupby("pair")["keep_"+variant].sum()
            check(per.iloc[:-1].eq(1).all() and use.sum() in (len(z)//2, (len(z)+1)//2), "pairs")
        out.append(table)
    return pd.concat(out, ignore_index=True)


if __name__ == "__main__":
    verify("FORECAST", "PAIR_CODE")
    result = prescreen(pd.read_csv(HERE/"locked/calls.csv"))
    save(result, Path(sys.argv[1]))
    print(result.groupby(["window", "arm"])[["keep_X", "keep_B", "first", "second"]].sum())
