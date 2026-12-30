"""Diagnostic only. Compare the one frozen strong-score subset to the rest and to matched Base."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import check, save
from .flow import HERE, verify
from .evidence import MONTHS, WAVE, build

SEED, N = 30122625, 20000
FIELDS = ["window", "minutes", "group", "side"]
SECTIONS = ["strong", "ordinary", "cold"]


def summarize(a, monthly):
    keys = [*FIELDS]+(["month"] if monthly else [])
    stacked = pd.concat([a.assign(side="all"), a.assign(side=np.where(a.First == 1, "long", "short"))])
    unique = a[["window", "month"] if monthly else ["window"]].drop_duplicates()
    target = unique.merge(pd.MultiIndex.from_product([[2, 5], SECTIONS, ["all", "long", "short"]],
                                names=["minutes", "group", "side"]).to_frame(index=False), how="cross")
    score = stacked.groupby(keys).agg(n=("d", "size"), end_ok=("end_ok", "sum"), base_ok=("base_ok", "sum"),
        resolved=("enrolled", "sum"), first_ok=("first_right", "sum"), base_first=("base_first", "sum"),
        untouched=("nohit", "sum"), timely=("timely", "sum"), strict=("strict_exact", "sum"),
        covered=("covered", "sum"), opposite=("opposite", "sum"), stale_keep=("still_strong", "sum"),
        funding_events=("crossed", "sum"), net7_sum=("net7", "sum"), net15_sum=("net15", "sum"))
    tab = score.reindex(pd.MultiIndex.from_frame(target[keys]), fill_value=0).reset_index()
    check((tab.n == tab.resolved+tab.untouched).all(), "first touch denominator")
    for new, col in [("end_rate", "end_ok"), ("base_end_rate", "base_ok"), ("first_all", "first_ok"),
                     ("net7", "net7_sum"), ("net15", "net15_sum"), ("strict_rate", "strict")]:
        tab[new] = tab[col]/tab.n.replace(0, np.nan)
    for new, col in [("first_rate", "first_ok"), ("base_first_rate", "base_first")]:
        tab[new] = tab[col]/tab.resolved.replace(0, np.nan)
    tab.loc[tab.group != "strong", "stale_keep"] = np.nan
    if not monthly:
        tab["per_month"] = tab.n/tab.window.map(MONTHS)
        tab["missed"] = (tab.window.map(WAVE)-tab.covered).where(tab.side.eq("all"))
    return tab


def contrast(table):
    part = table.query("window == 'primary' and side == 'all'")
    draws = np.random.Generator(np.random.PCG64(SEED)).integers(0, 30, size=(N, 30))
    result = []
    for m in (2, 5):
        a = part[part.minutes == m]
        top = a[a.group == "strong"].sort_values("month")
        other = a[a.group == "ordinary"].sort_values("month")
        check(len(top) == len(other) == 30 and np.array_equal(top.month, other.month), "paired month set")
        for name, group, column in [("ordinary", other, "first_ok"), ("Base", top, "base_first")]:
            counts = np.stack([top.first_ok, top.resolved, group[column], group.resolved], axis=1)
            u, v, x, y = counts.sum(axis=0)
            t, n, c, k = counts[draws].sum(axis=1).T
            included = (n > 0) & (k > 0)
            delta = (t[included]/n[included]-c[included]/k[included])*100
            lo, hi = np.quantile(delta, [0.00625, 0.99375])
            result.append(dict(minutes=m, other=name, first_ok=u, strong_n=v, other_ok=x, other_n=y,
                               diff_pp=100*(u/v-x/y), low_pp=lo, high_pp=hi,
                               draws=N, dropped=int((~included).sum()), seed=SEED))
    return pd.DataFrame(result)


def run(dest):
    verify("BAND", "BAND_LOCK", "SELECTIVITY", "DISPLAY", "FOCUS")
    roster = pd.read_csv(HERE/"selective/lock/calls.csv")
    frame = build()["rows"].merge(roster[["d", "window", "month", "First", "group", "still_strong"]],
                                  on=["d", "window", "month", "First"], validate="m:1")
    check(len(frame) == 1776 and frame.group.isin(SECTIONS).all(), "all calls")
    frame["crossed"] = frame.event.gt(0).astype(int)
    total = summarize(frame, False)
    monthly = summarize(frame, True)
    intervals = contrast(monthly)
    dest.mkdir()
    save(total, dest/"summary.csv")
    save(monthly, dest/"monthly.csv")
    save(intervals, dest/"differences.csv")
    print(total.query("side == 'all' and group != 'cold'")[
        "window minutes group n first_ok resolved end_ok strict covered stale_keep net7".split()].to_string(index=False))
    print(intervals.to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
