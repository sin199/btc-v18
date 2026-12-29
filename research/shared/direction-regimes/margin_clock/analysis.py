"""Frozen direction, reversal and correction comparisons. No optimization on test prices."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .common import (HERE, OLD, AGES, CALENDARS, WINDOWS, MODELS, TIMES, SIDES, check, save,
                     verify, write_json)

MONTHS = pd.date_range("2023-12", "2026-12", freq="MS", inclusive="left").strftime("%Y-%m")
METRICS = ["n", "issued", "silent", "unpriced", "flat", "flagged", "right", "priced", "charged",
           "moved_before", "first", "wrong_first", "early_right"]
MONEY = ["gross", "funding", "net7", "net15bp"]
SEED = 29122611


def columns(arm):
    return MODELS if arm == "P" else MODELS[:-1]


def measure(rows, names):
    r = rows.reset_index(drop=True)
    side = r[list(names)].to_numpy(dtype=int).T
    active = side != 0
    priced = active & r.priced.to_numpy().astype(bool)
    hit = r.actual.to_numpy()*side > 0
    first = r.first_side.to_numpy()*side
    gross = np.where(priced, r.move.to_numpy()*side, np.nan)
    fee = np.where(priced, r.fee.to_numpy()*side, np.nan)
    mid = gross-fee
    turn = r.turnover.to_numpy()
    data = dict(n=np.ones_like(side), issued=active, silent=~active,
                unpriced=r.priced.to_numpy() == 0, flat=(r.actual.to_numpy() == 0) & (r.priced.to_numpy() == 1),
                flagged=r.suspect.to_numpy(), right=hit, priced=priced,
                charged=(r.event.to_numpy() > 0) & priced,
                moved_before=r.pre.to_numpy() >= 0,
                first=(first > 0) & (r.path.to_numpy() == 1),
                wrong_first=(first < 0) & (r.path.to_numpy() == 1),
                early_right=hit & (side*r.early.to_numpy() == 1),
                gross=gross, funding=fee, net7=mid-7*turn, net15bp=mid-15*turn)
    return side, {k: np.broadcast_to(v, side.shape) for k, v in data.items()}


def ratio(a, b):
    return a/b if b else np.nan


def stats(data, weights, group):
    total = {k: int(data[k][group].sum()) for k in METRICS}
    total["rate"] = ratio(total["right"], total["n"])
    total["first_rate"] = ratio(total["first"], total["n"])
    total["early_rate"] = ratio(total["early_right"], total["n"])
    for name in MONEY:
        total[name] = ratio(np.nansum(data[name][group]), total["priced"])
    return dict(**weights, **total)


def tables(r, arm, window, age, wait, summary, monthly, changes):
    names = columns(arm)
    side, data = measure(r, names)
    main = dict(window=window, arm=arm, age=age, wait=wait)
    dates = MONTHS[:30] if window == "primary" else MONTHS[30:]
    mask = r.month.to_numpy()[None, :] == dates.to_numpy()[:, None]
    check(mask.sum() == len(r), "month partition")
    x = data["right"][0]
    for j, name in enumerate(names):
        for group, sign in SIDES.items():
            own = side[j] == sign if sign else np.ones(len(r), bool)
            attrs = dict(**main, method=name, side=group)
            summary.append(stats(data, attrs, (j, own)))
            for month, valid in zip(dates, mask, strict=True):
                monthly.append(stats(data, dict(**attrs, month=month), (j, valid & own)))
            if j == 0:
                continue
            use = side[0] == sign if sign else own
            z = data["right"][j]
            add = int((use & x & ~z).sum())
            lost = int((use & z & ~x).sum())
            changes.append(dict(**main, reference=name, by_X=group, n=int(use.sum()),
                                disagree=int((use & (side[0] != side[j])).sum()),
                                both=int((use & x & z).sum()), fixed=add, damaged=lost,
                                neither=int((use & ~x & ~z).sum()), gain=add-lost))


def intervals(r, key, names, idx):
    n = r["n"].iloc[0].sum()
    count = r["n"].to_numpy()
    check((count == count[:1]).all(), "identical denominators")
    wins = r["right"].to_numpy()
    ref = wins[1:].sum(axis=1)
    hardest = int(np.argmax(ref)) + 1
    best = int(ref.max())
    right = int(wins[0].sum())
    ret = dict(**key, n=int(n), x=right, winner=names[hardest], base=best,
               best_ties="|".join(name for j, name in enumerate(names[1:]) if ref[j] == best),
               delta=ratio(right-best, n), lo=np.nan, hi=np.nan, empty=0, passes=0)
    if idx is not None:
        sizes = count[0, idx].sum(axis=1)
        samples = np.stack([row[idx].sum(axis=1) for row in wins])
        mask = sizes > 0
        ret["empty"] = int((~mask).sum())
        if mask.any():
            diff = (samples[0, mask]-np.max(samples[1:, mask], axis=0))/sizes[mask]
            ret["lo"], ret["hi"] = map(float, np.quantile(diff, [.00625, .99375]))
            ret["passes"] = int(ret["empty"] == 0 and ret["lo"] > 0)
    return ret


def paired(monthly):
    idx = np.random.Generator(np.random.PCG64(SEED)).integers(30, size=(20000, 30))
    out = []
    flat = monthly[monthly.side == "all"]
    for (window, arm, age, wait), rows in flat.groupby(["window", "arm", "age", "wait"]):
        names = columns(arm)
        counts = {k: rows.pivot(index="method", columns="month", values=k).loc[list(names)]
                  for k in ("n", "right")}
        primary = age == 5 and window == "primary"
        key = dict(window=window, arm=arm, age=int(age), wait=int(wait))
        out.append(intervals(counts, key, names, idx if primary else None))
    return pd.DataFrame(out)


def wait_stability(ledger):
    table = []
    for (age, arm, window), z in ledger.groupby(["age", "arm", "window"]):
        a, b = [z[z.wait == lag].sort_values("d") for lag in TIMES]
        check(a.d.to_list() == b.d.to_list(), "same decisions")
        for name in columns(arm):
            side = a[name].to_numpy()
            hit_a, hit_b = [side*x.actual.to_numpy() > 0 for x in (a, b)]
            for group, sign in SIDES.items():
                keep = side == sign if sign else np.ones(len(side), bool)
                table.append(dict(age=age, arm=arm, window=window, method=name, side=group,
                                  n=int(keep.sum()), both=int((keep & hit_a & hit_b).sum()),
                                  only2=int((keep & hit_a & ~hit_b).sum()),
                                  only5=int((keep & ~hit_a & hit_b).sum()),
                                  neither=int((keep & ~hit_a & ~hit_b).sum())))
    return pd.DataFrame(table)


def verdict(summary, ci):
    results = {}
    for arm in CALENDARS:
        a = summary.query("arm == @arm and age == 5 and window == 'primary' and method == 'X'")
        all_rows = a[a.side == "all"]
        side_rows = a[a.side != "all"]
        main = ci.query("arm == @arm and age == 5 and window == 'primary'")
        check(len(all_rows) == 2 and len(side_rows) == 4 and len(main) == 2, "main design")
        flags = dict(volume=bool((all_rows.issued >= 600).all()),
                     support=bool((side_rows.n >= 100).all()),
                     accuracy=bool((a.rate >= .7).all()),
                     gain=bool((main.passes == 1).all()))
        results[arm] = dict(**flags, passed=all(flags.values()))
    return dict(primary=results, seed=SEED, samples=20000, confidence=.9875, comparisons=4)


def previous(summary):
    s = pd.read_csv(OLD/"chronology-results/summary.csv")
    original = s[s.method == "P60"].copy()
    original["wait"] = original.lag//60-1
    x = summary.query("age == 5 and arm == 'P' and method == 'O'").merge(
        original, on=["wait", "side", "window"], suffixes=("_here", "_then"), validate="1:1")
    check(len(x) == 12, "old reference")
    for name in ["n", "right", "flat", "charged", "priced"]:
        check(np.array_equal(x[name+"_here"], x[name+"_then"]), name)
    for held, old in [("net7", "net"), ("net15bp", "stress"), ("funding_here", "funding_then")]:
        check(np.allclose(x[held], x[old], rtol=0, atol=1e-9), "previous costs")


def run(ledger, out):
    verify("INPUTS", "FORECAST", "RECEIPTS")
    check(ledger.read_bytes() == (HERE/"observations/ledger.csv.gz").read_bytes(), "locked prices")
    r = pd.read_csv(ledger, float_precision="round_trip")
    totals, by_month, corrections = [], [], []
    for key, group in r.groupby(["arm", "window", "age", "wait"]):
        tables(group, *key, totals, by_month, corrections)
    summary = pd.DataFrame(totals)
    previous(summary)
    monthly = pd.DataFrame(by_month)
    ci = paired(monthly)
    check(len(ci) == len(AGES)*len(CALENDARS)*len(WINDOWS)*len(TIMES), "groups")
    result = verdict(summary, ci)
    out.mkdir()
    save(summary, out/"summary.csv")
    save(monthly, out/"monthly.csv.gz")
    save(pd.DataFrame(corrections), out/"corrections.csv")
    save(ci, out/"contrasts.csv")
    save(wait_stability(r), out/"stability.csv")
    write_json(out/"decision.json", result)
    print(result)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
