"""Scale the signed First scores against earlier Q clocks, without reading evaluation prices."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock.clock import cool, rank
from margin_clock.common import M, START, check, perp, save
from margin_clock.model import score
from .flow import HERE, verify, read_grid
from .predict import features, MIN_WARM, LIMIT

DAY = 1440*M


def band(history, scores):
    history = np.sort(abs(np.asarray(history, dtype=np.int64)))
    count = len(history)-np.searchsorted(history, abs(np.asarray(scores, dtype=np.int64)), side="left")
    label = np.where(count*4 < len(history), "strong", "ordinary") if len(history) >= 40 else np.full(len(count), "cold")
    return count, label


def run(bars, flow, out):
    verify("ORIGIN", "FLOW", "ENGINE", "GRID", "LOCK", "LAG", "SELECTIVITY", "BAND")
    data = read_grid(flow)
    btc = perp(bars)
    past = data[data.ok == 1].copy()
    history, ge = rank(past.h.to_numpy()+1, past.q.to_numpy())
    ref = past[(history >= MIN_WARM) & (ge < LIMIT) & (past.q != 0)].copy()
    ref["d"] = START+(ref.h+1)*M
    roster = pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'")[
        ["block", "window", "month", "d", "First", "z_First"]]
    lag = pd.read_csv(HERE/"lag/inputs.csv.gz").query("lag_input == 1")[["d", "z", "status"]]
    roster = roster.merge(lag, on="d", validate="1:1")
    scaled, sent, populations = [], [], []
    for block in json.loads((HERE/"lock/models.json").read_text())["blocks"]:
        a = block["start"]
        available = ref[(ref.d >= a-541*DAY) & (ref.d+36*M <= a-DAY)]
        rows = available.loc[cool(available.h.to_numpy()+1)].copy()
        old = btc[:(a-START)//M-1440]
        nums = score(features(old, rows), block["fits"]["First"])
        scaled.append(pd.DataFrame(dict(block=a, d=rows.d, z=nums)))
        for sign in [1, -1]:
            subset = roster[(roster.block == a) & (roster.First == sign)].copy()
            hist = nums[nums*sign > 0]
            ge, group = band(hist, subset.z_First)
            nlag, stale = band(hist, subset.z)
            subset["history"] = len(hist)
            subset["ge"] = ge
            subset["group"] = group
            subset["lag_ge"] = nlag
            subset["still_strong"] = ((group == "strong") & subset.status.eq("same") & (stale == "strong"))*1
            sent.append(subset)
            # Strictly exceed the kth largest score, including ties in the historical count.
            bound = int(np.sort(abs(hist))[::-1][(len(hist)-1)//4]) if len(hist) >= 40 else -1
            check(np.array_equal(group == "strong", (bound >= 0) & (abs(subset.z_First) > bound)), "cutoff")
            populations.append(dict(block=a, side=sign, reference=len(hist), last=int(rows.d.max()),
                                    threshold_exclusive=bound, n=len(subset),
                                    strong=int((group == "strong").sum()), cold=int((group == "cold").sum()),
                                    lagged=int(subset.still_strong.sum())))
    calls = pd.concat(sent, ignore_index=True).sort_values("d").reset_index(drop=True)
    check(len(calls) == len(roster) == 888 and calls.d.tolist() == roster.d.tolist(), "aligned calls")
    out.mkdir()
    save(pd.concat(scaled), out/"reference.csv.gz")
    save(pd.DataFrame(populations), out/"threshold.csv")
    save(calls, out/"calls.csv")
    print(calls.groupby(["window", "group", "First"]).size().to_string())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
