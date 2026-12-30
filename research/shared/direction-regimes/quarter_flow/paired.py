"""Volatility only. Earlier controls are joined after matched times have been committed."""
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np
import pandas as pd

from margin_clock.common import save, perp, check
from .flow import HERE, verify
from .grade import HORIZONS
from .match import FACTORS
from .receipts import cash, market, waves, one

STATS = ["resolved", "early", "too_fast", "no_hit", "unclear", "sustained", "wave", "by_anchor"]
SEED = 30122612


def summarize_row(r):
    ok = r.state == "single"
    return dict(resolved=int(ok), early=int(r.fresh == 0), too_fast=int(ok and r["first"] < 5),
                no_hit=int(r.state == "untouched"), unclear=int(r.state in ("unknown", "both")),
                sustained=int(r.sustained), wave=int(r.wave_start > 0),
                by_anchor=int(r.wave_start > 0 and r.received <= r.anchor_start))


def labels(a, bars):
    p, deals, rates = perp(bars), market(), cash()
    ref = {w: {k: a[k].to_numpy() for k in ("touch", "side", "anchor")} for w, a in waves().items()}
    examples = a.loc[a.control > 0, ["window", "control"]].drop_duplicates().sort_values("control")
    rows = []
    for x in examples.itertuples():
        m = pd.Timestamp(x.control, unit="ms", tz="UTC").strftime("%Y-%m")
        point = SimpleNamespace(clock="Control", d=x.control, month=m, window=x.window)
        for lag in (2, 5):
            rows.append(one(point, lag, p, deals, rates, ref[x.window], defaultdict(set)))
    return pd.DataFrame(rows)


def analyze(matches, late):
    outcomes = pd.read_csv(HERE/"paths/prices.csv.gz")
    treated = outcomes[outcomes.clock.eq("Q")].set_index(["d", "minutes"])
    controls = late.set_index(["d", "minutes"])
    pairs = []
    for p in matches[matches.control > 0].itertuples():
        for lag in (2, 5):
            x = summarize_row(treated.loc[p.d, lag])
            y = summarize_row(controls.loc[p.control, lag])
            row = dict(group=p.group, window=p.window, month=p.month, minutes=lag, d=p.d, control=p.control)
            row.update(x)
            row.update({"c_"+k: v for k, v in y.items()})
            pairs.append(row)
    table = pd.DataFrame(pairs)
    rng = np.random.Generator(np.random.PCG64(SEED))
    boot = rng.integers(0, 30, (20000, 30))
    result, monthly = [], []
    for (group, w, lag), g in table.groupby(["group", "window", "minutes"]):
        for key in STATS:
            x, y = g[key], g["c_"+key]
            a = pd.DataFrame(dict(n=1, Q=x, control=y, month=g.month, plus=(x > y)*1, minus=(x < y)*1))
            b = a.groupby("month").sum().reindex(HORIZONS[w], fill_value=0)
            monthly.append(b.rename_axis("month").reset_index().assign(group=group, window=w, minutes=lag,
                                                                        metric=key))
            v, n = (b.Q-b.control).to_numpy(), b.n.to_numpy()
            omit = (v.sum()-v)/(n.sum()-n)
            row = dict(group=group, window=w, minutes=lag, metric=key, n=len(x),
                       treated=int(x.sum()), control=int(y.sum()), same_positive=int((x*y).sum()),
                       plus=int((x > y).sum()), minus=int((y > x).sum()),
                       delta_pp=100*(x.mean()-y.mean()), omit_low=100*omit.min(), omit_high=100*omit.max())
            if w == "primary":
                den = n[boot].sum(axis=1)
                check((den > 0).all(), "empty pair resample")
                diff = 100*v[boot].sum(axis=1)/den
                low, high = np.quantile(diff, [.00625, .99375])
                row.update(lo=low, hi=high, draws=len(boot), seed=SEED)
            result.append(row)
    return table, pd.DataFrame(result), pd.concat(monthly, ignore_index=True)


def balance(matches):
    out = []
    for (w, group), a in matches.groupby(["window", "group"]):
        g = a[a.control > 0]
        for key in FACTORS:
            delta = g[key]-g["c_"+key]
            factor = 1e4 if key == "abs_p" else 100
            out.append(dict(window=w, group=group, feature=key, total=len(a), paired=len(g),
                  excluded=len(a)-len(g), mean_Q=g[key].mean()/factor, mean_control=g["c_"+key].mean()/factor,
                  mean_abs=delta.abs().mean()/factor, max_abs=delta.abs().max()/factor,
                  mean_shift_min=g["shift"].abs().mean(), weeks=g.weeks.mean()))
    return pd.DataFrame(out)


def run(bars, dest):
    verify("ORIGIN", "PRICE", "PATHS", "MATCH_CODE", "PAIRS", "MATCH_SCORE")
    matches = pd.read_csv(HERE/"paired/pairs.csv")
    controls = labels(matches, bars)
    table, aggregate, monthly = analyze(matches, controls)
    dest.mkdir()
    save(controls, dest/"controls.csv.gz")
    save(table, dest/"onsite.csv.gz")
    save(aggregate, dest/"summary.csv")
    save(monthly, dest/"month.csv")
    save(balance(matches), dest/"balance.csv")
    print(aggregate.query("metric == 'sustained'").round(3).to_string(index=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
