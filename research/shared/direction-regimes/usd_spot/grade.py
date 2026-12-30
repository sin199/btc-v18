"""Join precommitted forecasts to public BTCUSDT receipts, with paired error accounting."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from margin_clock.common import check, save, write_json
from .forecast import HERE, ROOT, M, verify

CALENDARS = ("Swap", "Wait")
CONTROLS = ("X", "B", "fade", "Long", "Short", "Match", "Raw", "FX", "Local", "Week")
RULES = ("USD", *CONTROLS, "Slow")
MONTHS = pd.date_range("2023-12", periods=36, freq="MS").strftime("%Y-%m").tolist()
RANGES = {"primary": MONTHS[:30], "recent": MONTHS[30:]}
MAIN = ["window", "calendar", "minutes"]
KEY = MAIN+["rule", "side"]
TOTAL = ["n", "issued", "correct", "early_hits", "same", "opposite_X", "fixed", "spoiled",
         "priced", "flat", "funded", "fallback"]
N_BOOT = 20_000
SEED = 30122601


def load():
    c = pd.read_csv(HERE/"lock/calls.csv").assign(Long=1, Short=-1)
    original = pd.read_csv(ROOT/"receipt_path/lock/calls.csv")
    pd.testing.assert_frame_equal(original, c[original.columns], check_exact=True)
    ep = pd.read_csv(ROOT/"receipt_path/results/endpoints.csv.gz")
    for _, g in ep.groupby("minutes"):
        pd.testing.assert_frame_equal(original, g[original.columns].reset_index(drop=True), check_exact=True)
    fields = ["d", "minutes", "entry", "entry_ms", "end", "end_ms", "pre_sec", "hit_sec",
              "first_side", "received", "event", "priced", "actual", "early", "move", "fee", "turnover"]
    merged = ep[fields].merge(c, on="d", validate="many_to_one")
    check(len(merged) == 2168 and sorted(merged.minutes.unique()) == [2, 5], "receipts")
    check((merged.d+merged.minutes*M == merged.received).all(), "time")
    check(merged[list(RULES)].isin([-1, 0, 1]).all().all(), "predictions")
    return c, merged


def decisions(endpoints):
    records = []
    for calendar in CALENDARS:
        e = endpoints[endpoints[calendar] == 1]
        check(e.groupby(["window", "minutes"]).received.diff().dropna().ge(60*M).all(), "spacing")
        for name in RULES:
            lag = {"Week": 10080, "Slow": 5}.get(name, 0)
            changed = e[name] != e.X
            issued = e[name] != 0
            hit = issued & (e[name] == e.actual)
            base = e.X == e.actual
            priced = issued & e.priced.eq(1)
            move = (e[name]*e.move).where(priced)
            funding = (e[name]*e.fee).where(priced)
            fallback = e["source_"+str(lag)] == 0 if name in (
                "USD", "FX", "Local", "Raw", "Match", "Slow", "Week") else np.zeros(len(e), bool)
            t = e.assign(calendar=calendar, rule=name, pred=e[name],
                         side=np.select([e[name].gt(0), e[name].lt(0)], ["long", "short"], "none"),
                         n=1, issued=issued*1, correct=hit*1, early_hits=(issued & (e[name] == e.early))*1,
                         same=(~changed)*1, opposite_X=(e[name] == -e.X)*1,
                         fixed=(hit & ~base)*1, spoiled=(base & ~hit)*1,
                         priced=priced*1, flat=(priced & (e.actual == 0))*1, funded=(priced & (e.event != 0))*1,
                         gross=move, funding=funding, net7=move-funding-7*e.turnover,
                         net15=move-funding-15*e.turnover, fallback=fallback*1)
            records.append(t)
    return pd.concat(records, ignore_index=True)


def summary(df, monthly=False):
    columns = KEY+(["month"] if monthly else [])
    combined = pd.concat([df, df.assign(side="all")], ignore_index=True)
    by = combined.groupby(columns)
    keys = pd.MultiIndex.from_tuples(
        [(w, c, m, name, side)+((month,) if monthly else ())
         for w in RANGES for c in CALENDARS for m in (2, 5)
         for name in RULES for side in ("all", "long", "short")
         for month in (RANGES[w] if monthly else [None])], names=columns)
    result = by[TOTAL].sum().reindex(keys, fill_value=0)
    result["accuracy"] = result.correct/result.n
    result["per_sent"] = result.correct/result.issued
    result["delta_vs_X"] = (result.fixed-result.spoiled)/result.n
    return result.join(by[["gross", "funding", "net7", "net15"]].mean()).reset_index()


def attribution(df):
    rows = []
    for k, t in df[df.rule == "USD"].groupby(MAIN):
        groups = dict(all=t.n == 1, usable=t.source_0 == 1, fallback=t.source_0 == 0,
                      X_short=t.X == -1, X_long=t.X == 1,
                      both_short=(t.X == -1) & (t.B == -1), both_long=(t.X == 1) & (t.B == 1),
                      split=t.X != t.B, raw_disagrees=t.Raw != t.USD, changed=t.USD != t.X)
        for group, mask in groups.items():
            v = t[mask]
            r = dict(zip(MAIN, k))
            r.update(group=group, n=len(v), changed=int((v.X != v.USD).sum()),
                     up=int((v.USD > 0).sum()), down=int((v.USD < 0).sum()),
                     fixed=int(v.fixed.sum()), spoiled=int(v.spoiled.sum()),
                     right_X=int((v.actual == v.X).sum()), right_USD=int(v.correct.sum()),
                     right_raw=int((v.actual.eq(v.Raw) & v.Raw.ne(0)).sum()),
                     net=int(v.fixed.sum()-v.spoiled.sum()))
            rows.append(r)
    return pd.DataFrame(rows)


def paired(monthly):
    rows = []
    sample = monthly[(monthly.window == "primary") & (monthly.side == "all")]
    ix = np.random.Generator(np.random.PCG64(SEED)).integers(0, 30, size=(N_BOOT, 30))
    weights = np.zeros((N_BOOT, 30), dtype=np.int64)
    np.add.at(weights, (np.arange(N_BOOT)[:, None], ix), 1)
    for cal in CALENDARS:
        for minutes in (2, 5):
            b = sample[(sample.calendar == cal) & (sample.minutes == minutes)]
            by_month = b.pivot(index="month", columns="rule", values="correct").loc[RANGES["primary"]]
            n = b[b.rule == "USD"].set_index("month").n.loc[by_month.index].to_numpy()
            check(n.sum() == 725 and (weights@n > 0).all(), "sample")
            count = weights@by_month.to_numpy()
            base = pd.DataFrame(count, columns=by_month.columns)
            for group, subset in (("best", CONTROLS), ("X", ["X"]), ("Raw", ["Raw"])):
                best = by_month[list(subset)].sum().idxmax()
                gap = (by_month.USD.sum()-by_month[best].sum())/n.sum()
                simulated = (base.USD-base[list(subset)].max(axis=1)).to_numpy()/(weights@n)
                a, z = np.quantile(simulated, [.0125, .9875])
                rows.append(dict(calendar=cal, minutes=minutes, comparison=group, leader=best,
                                 delta=gap, low=a, high=z, draws=N_BOOT, seed=SEED))
    return pd.DataFrame(rows)


def coverage(df, dest):
    waves = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    result, edges = [], []
    for (win, cal, minute), part in df.groupby(MAIN):
        universe = waves[waves.window == win].sort_values("touch")
        touch, sign = universe.touch.to_numpy(), universe.side.to_numpy()
        check((np.diff(touch) >= 60*M).all(), "separated waves")
        for offset in (0, 59):
            t = touch+offset*1000
            key = dict(window=win, calendar=cal, minutes=minute, offset=offset)
            for name in RULES:
                g = part[part.rule == name].sort_values("received")
                r = g.received.to_numpy()
                j = r.searchsorted(t-5*M, side="right")-1
                live = (j >= 0) & (r[j] >= t-30*M)
                val = np.where(live, g.pred.to_numpy()[j]*sign, 0)
                x = np.where(live, g.X.to_numpy()[j]*sign, 0)
                if name == "USD":
                    for i in np.flatnonzero(live):
                        edges.append(dict(**key, touch=touch[i], direction=sign[i], d=r[j[i]]-minute*M,
                                          lead_s=(t[i]-r[j[i]])//1000, USD=sign[i]*val[i], X=sign[i]*x[i]))
                for side, ids in (("all", sign != 0), ("up", sign == 1), ("down", sign == -1)):
                    a = val[ids]
                    hit = a == 1
                    old = x[ids] == 1
                    result.append(dict(**key, rule=name, wave=side, n=len(a), hits=hit.sum(),
                                       opposite=(a == -1).sum(), absent=(a == 0).sum(),
                                       missed=(~hit).sum(), recall=hit.mean(),
                                       extra=(hit & ~old).sum(), lost=(old & ~hit).sum()))
    save(pd.DataFrame(edges), dest/"links.csv")
    save(pd.DataFrame(result), dest/"waves.csv")


def judge(all_rows, intervals, months):
    out = dict(rule="USD", calendar="Swap", threshold=.70, passed=True, checks=[])
    for m in (2, 5):
        mask = dict(window="primary", calendar="Swap", rule="USD", minutes=m)
        def choose(table):
            return table[(table[list(mask)] == pd.Series(mask)).all(axis=1)]
        selected = choose(all_rows).set_index("side")
        compare = intervals[(intervals.calendar == "Swap") & (intervals.minutes == m) &
                            (intervals.comparison == "best")].iloc[0]
        failures = []
        if selected.issued["all"] < 600:
            failures.append("count")
        for side in ("long", "short"):
            if selected.issued[side] < 100:
                failures.append(side+"_count")
        for group in ("all", "long", "short"):
            if selected.n[group] == 0 or 10*selected.correct[group] < 7*selected.n[group]:
                failures.append(group+"_accuracy")
        if compare.low <= 0:
            failures.append("best_interval")
        by_month = choose(months)
        large = int((by_month[by_month.side == "all"].issued >= 20).sum())
        out["checks"].append(dict(minutes=m, months_ge20=large, failures=failures))
        out["passed"] &= not failures
    return out


def grade(dest):
    verify("BEFORE", "SOURCE", "LOCK", "GRADING")
    _, endpoints = load()
    df = decisions(endpoints)
    result = summary(df)
    months = summary(df, True)
    bounds = paired(months)
    dest.mkdir()
    save(result, dest/"summary.csv")
    save(months, dest/"months.csv.gz")
    save(attribution(df), dest/"changes.csv")
    save(bounds, dest/"paired.csv")
    coverage(df, dest)
    write_json(dest/"decision.json", judge(result, bounds, months))
    fields = ["window", "calendar", "month", "d", "arm", "minutes", "X", "B", "Raw", "USD",
              "source_0", "received", "entry_ms", "entry", "end_ms", "end", "actual", "early",
              "correct", "fixed", "spoiled", "event", "gross", "funding", "net7", "net15"]
    save(df.loc[df.rule == "USD", fields], dest/"ledger.csv.gz")
    print(json.loads((dest/"decision.json").read_text()))


if __name__ == "__main__":
    grade(Path(sys.argv[1]))
