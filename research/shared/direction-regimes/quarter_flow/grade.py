"""Score every frozen prediction at fixed receipt prices. No fitting or candidate selection."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import check, save, write_json
from .flow import HERE, ROOT, verify
from .predict import RULES
from .receipts import LAGS

ALL = [*RULES, "CloseBase", "Prior", "Agree"]
HORIZONS = {"primary": pd.date_range("2023-12", periods=30, freq="MS").strftime("%Y-%m").tolist(),
            "recent": pd.date_range("2026-06", periods=6, freq="MS").strftime("%Y-%m").tolist()}
COST = ["gross", "funding", "net7", "net15"]
TOTAL = ["n", "issued", "priced", "funded", "flat", "missing", "end_ok", "resolved", "first_ok",
         "both", "unknown", "untouched", "fresh", "early_hit", "eligible", "early_right", "sustained",
         "strict", "opposite_end", "both_ok", "net7_pos", "net15_pos", "wave", "before_anchor"]


def ledger():
    a = pd.read_csv(HERE/"lock/calls.csv").merge(pd.read_csv(HERE/"transfer/extra.csv"),
             on=["clock", "block", "d"], how="outer", validate="one_to_one")
    check(not a.isna().any().any(), "forecasts")
    a = a[["d", "clock", "window", "month", "block", "prior_block", *ALL]]
    old = pd.read_csv(ROOT/"usd_spot/lock/calls.csv")
    old = old.loc[old.Swap == 1, ["d", "window", "month", "block", "X"]].assign(clock="Old")
    for rule in ALL:
        old[rule] = 0
    old["prior_block"] = 0
    a["X"] = 0
    signals = pd.concat([a, old], ignore_index=True)
    base = pd.read_csv(HERE/"paths/prices.csv.gz", float_precision="round_trip")
    table = base.merge(signals, how="left", on=["d", "clock", "month", "window"], validate="m:1")
    check(len(table) == len(signals)*4 and not table[[*ALL, "X"]].isna().any().any(), "priced slots")
    return table


def score(a, rule):
    s = a[rule]
    side = np.select([s > 0, s < 0], ["long", "short"], default="none")
    issued = s.ne(0)
    marked = issued & a.move.notna()
    hit = issued & a.actual.eq(s)
    early = issued & a.touch_side.eq(s)
    gross, fee = (s*a.move).where(marked), (s*a.fee).where(marked)
    n7, n15 = (gross-fee-c*a.turns for c in (7, 15))
    out = a[["clock", "window", "month", "block", "d", "minutes"]].copy()
    return out.assign(rule=rule, side=side, pred=s, n=1, issued=issued*1, priced=marked*1,
                      funded=(marked & a.event.ne(0))*1, flat=(marked & a.actual.eq(0))*1,
                      missing=a.move.isna()*1, end_ok=hit*1, resolved=a.state.eq("single")*1,
                      first_ok=early*1, both=a.state.eq("both")*1, unknown=a.state.eq("unknown")*1,
                      untouched=a.state.eq("untouched")*1, fresh=a.fresh,
                      early_hit=(a.state.eq("single") & a["first"].lt(5))*1,
                      eligible=a.eligible, early_right=early*a.eligible, sustained=a.sustained,
                      strict=early*a.sustained, opposite_end=(a.touch_side*a.actual < 0)*1,
                      both_ok=(early & hit)*1, gross=gross, funding=fee, net7=n7, net15=n15,
                      net7_pos=n7.gt(0)*1, net15_pos=n15.gt(0)*1,
                      wave=(issued & (s == a.side_start))*1,
                      before_anchor=(issued & (s == a.side_start) & (a.received <= a.anchor_start))*1)


def stack(a):
    data = []
    for clock, group in a.groupby("clock"):
        for rule in (["X"] if clock == "Old" else ALL):
            sub = group[group.prior_block > 0] if rule in ("Prior", "Agree") else group
            data.append(score(sub, rule))
    return pd.concat(data, ignore_index=True)


def rates(stats):
    ratio = lambda num, den: stats[num]/stats[den].replace(0, np.nan)
    stats["accuracy"] = ratio("end_ok", "n")
    stats["first_accuracy"] = ratio("first_ok", "resolved")
    stats["first_all"] = ratio("first_ok", "n")
    stats["early_accuracy"] = ratio("early_right", "eligible")
    stats["end_issued"] = ratio("end_ok", "issued")
    stats["strict_all"] = ratio("strict", "n")
    uncertainty = stats.both+stats.unknown
    denom = stats.resolved+uncertainty
    stats["first_low"] = stats.first_ok/denom.replace(0, np.nan)
    stats["first_high"] = (stats.first_ok+uncertainty)/denom.replace(0, np.nan)
    return stats


def summarize(z, keys, index=None):
    g = z.groupby(keys, sort=True)
    values = g[TOTAL].sum()
    if index is not None:
        values = values.reindex(index, fill_value=0)
    check((values.n == values.resolved+values.untouched+values.unknown+values.both).all(),
          "first touch accounting")
    return rates(values.join(g[COST].mean())).reset_index()


def aggregates(z, bymonth):
    fields = ["clock", "window", "minutes", "rule", "side"]+(["month"] if bymonth else [])
    rows = []
    for cal in ("Old", "Q", "P"):
        for window, months in HORIZONS.items():
            for rule in (["X"] if cal == "Old" else ALL):
                actual = months[6:] if rule in ("Prior", "Agree") and window == "primary" else months
                rows.extend([(cal, window, lag, rule, side)+((month,) if bymonth else ())
                          for lag in LAGS for side in ("all", "long", "short")
                          for month in (actual if bymonth else [""])])
    grid = pd.MultiIndex.from_tuples(rows, names=fields)
    pool = pd.concat([z, z.assign(side="all")], ignore_index=True)
    return summarize(pool, fields, grid)


def contrast(monthly):
    gen = np.random.Generator(np.random.PCG64(30122611))
    draws = gen.integers(0, 30, size=(20000, 30))
    weights = np.eye(30, dtype=int)[draws].sum(axis=1)
    out = []
    for lag in (2, 5):
        panel = monthly.query("clock == 'Q' and side == 'all' and window == 'primary' and minutes == @lag")
        for metric, key, count in (("first", "first_ok", "resolved"), ("end", "end_ok", "n")):
            names = [*RULES, "CloseBase"]
            hits = panel.pivot(index="month", columns="rule", values=key).loc[HORIZONS["primary"], names]
            totals = panel.pivot(index="month", columns="rule", values=count).loc[HORIZONS["primary"], names]
            check((totals.nunique(axis=1) == 1).all(), "fixed denominators")
            n = totals.First.to_numpy()
            den = weights@n
            observed = (hits.sum()/n.sum()).to_dict()
            vals = pd.DataFrame((weights@hits.to_numpy())/np.where(den > 0, den, np.nan)[:, None], columns=names)
            for compare in ("best", "expanded", "Base", "Close", "WithQ", "CloseBase"):
                rivals = RULES[1:] if compare == "best" else names[1:] if compare == "expanded" else [compare]
                winner = max(rivals, key=observed.get)
                diffs = vals.First-vals[rivals].max(axis=1)
                low, high = np.quantile(diffs, [.00625, .99375])
                out.append(dict(minutes=lag, metric=metric, compare=compare, best=winner,
                                n=int(n.sum()), rate=observed["First"], control=observed[winner],
                                diff=observed["First"]-observed[winner], low=low, high=high,
                                draws=len(diffs), empty=int((den == 0).sum()), seed=30122611))
    return pd.DataFrame(out)


def gate(summary, delta):
    a = summary.query("clock == 'Q' and rule == 'First' and window == 'primary' and minutes in [2,5]")
    b = delta[delta["compare"] == "best"]
    check(len(a) == 6 and len(b) == 4, "preregistered checks")
    tests = {"frequency": bool((a[a.side == "all"].issued >= 600).all()),
             "both_sides": bool((a[a.side != "all"].issued >= 100).all())}
    for x in a.itertuples():
        for num, den, label in [(x.end_ok, x.n, "end"), (x.first_ok, x.resolved, "first")]:
            tests[f"{label}_{x.minutes}_{x.side}"] = bool(den > 0 and 10*num >= 7*den)
    for q in b.itertuples():
        tests[f"beat_{q.metric}_{q.minutes}"] = bool(q.empty == 0 and q.low > 0)
    return dict(candidate="Q First", phase="historical minute", tests=tests, passed=all(tests.values()),
                failed=[k for k, v in tests.items() if not v])


def run(dest):
    verify("ORIGIN", "PATHS", "PRICE", "LOCK", "EXTRA", "REFIT", "GRADE")
    panel = ledger()
    all_scores = stack(panel)
    summary, monthly = [aggregates(all_scores, tag) for tag in (False, True)]
    intervals = contrast(monthly)
    result = gate(summary, intervals)
    dest.mkdir()
    save(panel, dest/"joined.csv.gz")
    save(summary, dest/"summary.csv")
    save(monthly, dest/"monthly.csv.gz")
    save(intervals, dest/"intervals.csv")
    write_json(dest/"gate.json", result)
    show = summary.query("minutes in (2,5) and rule in ('First','X') and (side == 'all' or clock == 'Q')")
    print(show[["clock", "window", "minutes", "side", "n", "end_ok", "resolved", "first_ok",
                "strict", "net7", "net15"]].round(3).to_string(index=False))
    print(intervals[intervals["compare"] == "best"].round(5).to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
