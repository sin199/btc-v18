"""Post-hoc error accounting only. No new picks, price thresholds or forecasting."""
import sys
from pathlib import Path

import pandas as pd
from data import check, save
from score import ARMS, locked

COLUMNS = ["unpriced", "stale_at_receipt", "path_unknown", "no_move", "double",
           "other_first", "too_fast", "time_uncertain", "faded", "success"]


def reason(x):
    if not x.entry or not x.exit:
        return "unpriced"
    if not x.fresh:
        return "stale_at_receipt"
    if x.state == "unknown":
        return "path_unknown"
    if x.state == "timeout":
        return "no_move"
    if x.state == "double":
        return "double"
    if x.touch != x.side:
        return "other_first"
    if x.state == "early":
        return "too_fast"
    if x.state == "uncertain":
        return "time_uncertain"
    check(x.state == "confirmed", "timing")
    return "success" if x.hit else "faded"


def explain(q, paths):
    rows, loss = [], []
    merged = paths.merge(q, on=["t", "side"], how="inner", validate="many_to_one")
    check(len(merged) == 2*len(q) == len(paths), "paired")
    check(not merged.duplicated(["t", "lag"]).any(), "repeated receipt")
    merged["reason"] = [reason(x) for x in merged.itertuples()]
    check((merged.reason.eq("success") == merged.strict).all(), "partition")
    for arm in ARMS:
        for s in (0, 1, -1):
            sub = merged[merged[arm].eq(1)]
            if s:
                sub = sub[sub.side == s]
            for lag, group in sub.groupby("lag"):
                for only_hits, selected in [("all", group), ("correct", group[group.hit == 1])]:
                    counts = selected.reason.value_counts().reindex(COLUMNS, fill_value=0)
                    check(counts.sum() == len(selected), "partition count")
                    rows.append(dict(model=arm, lag=lag, side=s, subset=only_hits,
                                     n=len(selected), **counts.to_dict()))
            fast = sub[sub.lag == 2].set_index("t").sort_index()
            slow = sub[sub.lag == 5].set_index("t").sort_index()
            check(fast.index.equals(slow.index), "clock pair")
            for flag in ("fresh", "hit", "strict"):
                a, b = fast[flag].astype(bool), slow[flag].astype(bool)
                loss.append(dict(model=arm, side=s, measure=flag, n=len(fast),
                                 both=(a & b).sum(), fast_only=(a & ~b).sum(),
                                 slow_only=(~a & b).sum(), neither=(~a & ~b).sum()))
    return pd.DataFrame(rows), pd.DataFrame(loss)


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    selection = locked(dest)
    attrition, clocks = explain(selection, pd.read_csv(dest / "paths.csv"))
    save(attrition, dest, "attrition")
    save(clocks, dest, "clocks")
