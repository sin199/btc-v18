"""Paired arrival experiment. All four X variants share a clock, weights and marks."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .analysis import measure, stats, MONTHS
from .coverage import align
from .common import check, verify, save, write_json, HERE, ROOT, SIDES
from .refresh import ARMS, PAIRS


def interval(delta, month, pick):
    a = pd.DataFrame({"gain": delta, "month": month})
    parts = a.groupby("month").gain.agg(["sum", "size"]).reindex(MONTHS[:30], fill_value=0)
    denominator = parts["size"].to_numpy()[pick].sum(axis=1)
    numerator = parts["sum"].to_numpy()[pick].sum(axis=1)
    keep = denominator > 0
    if not keep.any():
        return dict(empty=len(pick), lo=np.nan, hi=np.nan, passes=0)
    lo, hi = np.quantile(numerator[keep]/denominator[keep], [.00625, .99375])
    return dict(empty=int((~keep).sum()), lo=lo, hi=hi, passes=int(keep.all() and lo > 0))


def one(rows, waves, pick):
    z = rows.sort_values("d", ignore_index=True)
    arm, window, wait = z.loc[0, ["arm", "window", "wait"]]
    tag = dict(arm=arm, window=window, wait=int(wait))
    sides, data = measure(z, ARMS)
    totals = []
    for j, name in enumerate(ARMS):
        for key, val in SIDES.items():
            take = (sides[j] == val) if val else np.ones(len(z), bool)
            totals.append(stats(data, dict(**tag, method=name, side=key), (j, take)))
    pairs = []
    for a, b in PAIRS:
        i, j = ARMS.index(a), ARMS.index(b)
        x = data["right"][i].astype(int)
        y = data["right"][j].astype(int)
        gain = x-y
        item = dict(**tag, method=a, reference=b, n=len(z), method_right=int(x.sum()),
                    reference_right=int(y.sum()), changed=int((sides[i] != sides[j]).sum()),
                    fixed=int((gain > 0).sum()), damaged=int((gain < 0).sum()),
                    lost_voice=int(((sides[i] == 0) & (sides[j] != 0)).sum()),
                    regained=int(((sides[i] != 0) & (sides[j] == 0)).sum()),
                    gain=int(gain.sum()), delta=float(gain.mean()))
        if window == "primary" and (a, b) == PAIRS[0]:
            item.update(interval(gain, z.month, pick))
        pairs.append(item)
    coverage = []
    for edge in (0, 59):
        when = waves.touch.to_numpy()+edge*1000
        truth = waves.side.to_numpy()
        index = align(z.d.to_numpy(), when, wait)
        for j, name in enumerate(ARMS):
            s = np.r_[sides[j], 0][index]
            for direction, group in [(0, "all"), (1, "up"), (-1, "down")]:
                use = (truth == direction) if direction else (truth != 0)
                correct = int(((s == truth) & use).sum())
                coverage.append(dict(**tag, method=name, edge=edge, group=group, total=int(use.sum()),
                                     aligned=correct, opposite=int(((s == -truth) & use).sum()),
                                     silent=int(((s == 0) & (index >= 0) & use).sum()),
                                     absent=int(((index < 0) & use).sum()), missed=int(use.sum())-correct))
    diagnostics = dict(**tag, n=len(z), gaps_before=int(z.margin_d.eq(0).sum()),
                       gaps_after=int(z.margin_e.eq(0).sum()), missing_bars=int(z.price_e.eq(0).sum()),
                       widened=int((z.quiet_e.eq(0) & z.price_e.eq(1)).sum()))
    return totals, pairs, coverage, diagnostics


def calculate(updated, original, waves):
    keys = ["d", "arm", "window", "month", "wait", "block", "b"]
    ledger = original[original.age == 5]
    result = updated.merge(ledger, on=keys, validate="1:1")
    check(len(result) == len(updated) == len(ledger) and (result.X00 == result.X).all(), "paired slots")
    pick = np.random.Generator(np.random.PCG64(29122612)).integers(30, size=(20000, 30))
    summary, pairs, cover, flags = [], [], [], []
    for (_, window, _), frame in result.groupby(["arm", "window", "wait"]):
        a, b, c, e = one(frame, waves[waves.window == window], pick)
        summary.extend(a)
        pairs.extend(b)
        cover.extend(c)
        flags.append(e)
    by = pd.DataFrame(pairs)
    main = by[by.passes.notna()]
    check(len(main) == 4, "four update comparisons")
    outcome = dict(comparisons=4, seed=29122612, level=.9875, resamples=20000,
                   positive_lower=int(main.passes.sum()), consistent=bool(main.passes.eq(1).all()))
    return (pd.DataFrame(summary), by, pd.DataFrame(cover), pd.DataFrame(flags)), outcome


def run(out):
    verify("INPUTS", "FORECAST", "CONFIRM", "RECEIPTS", "UPDATE_LOCK")
    updated = pd.read_csv(HERE/"updates.csv")
    original = pd.read_csv(HERE/"observations/ledger.csv.gz", float_precision="round_trip")
    events = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    tables, decision = calculate(updated, original, events)
    primary = pd.read_csv(HERE/"results/summary.csv").query("age == 5 and method == 'X'")
    fresh = tables[0].query("method == 'X00'")
    for col in ("n", "right", "early_right", "net7", "net15bp"):
        check(np.allclose(primary[col], fresh[col], rtol=0, atol=1e-9, equal_nan=True), col)
    out.mkdir()
    for table, name in zip(tables, ["summary", "changes", "waves", "status"], strict=True):
        save(table, out/(name+".csv"))
    write_json(out/"decision.json", decision)
    print(decision)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
