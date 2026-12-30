"""All pulse signs and timestamps are committed before this module reads outcomes."""
from decimal import Decimal
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from margin_clock.common import PRIMARY, M, save, write_json, check
from ..forecast import verify, ROOT, HERE

P = HERE/"pulse"
RULES = ["Lead", "X", "B", "USD", "RawLead", "FxLead", "LocalLead", "Fade", "Reverse", "Long", "Short"]
LAGS = [2, 5, 7, 10]
MO = pd.date_range("2023-12", periods=36, freq="MS").strftime("%Y-%m").tolist()
WINDOWS = dict(primary=MO[:30], recent=MO[30:])
SEED = 30122602
COUNT = ["n", "issued", "correct", "diff_X", "fixed", "spoiled", "priced", "flat", "funded", "suspect"]
COST = ["gross", "funding", "net7", "net15"]


def payments():
    f = pd.read_csv(ROOT/"onset_clock/settlements.csv", dtype=str)
    values = np.array([float(Decimal(v.rate)*Decimal(v.mark)*100) for v in f.itertuples()])
    return f.event_ms.to_numpy(dtype=np.int64), values


def evaluate(calls):
    times, cash = payments()
    q = []
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as grid:
        prices, delays, suspect = [grid[tag].astype(np.int64) for tag in ("price", "delay", "suspect")]
    for lag in LAGS:
        r = calls.d.to_numpy()+lag*M
        at = (r-PRIMARY)//M
        check(at.min() >= 0 and (at+30).max() < len(prices) and ((r-PRIMARY) % M == 0).all(), "grid")
        entry, end = [np.where(delays[j] < 10000, prices[j], 0) for j in (at, at+30)]
        x, y = np.where(entry > 0, r+delays[at], 0), np.where(end > 0, r+30*M+delays[at+30], 0)
        live = (x > 0) & (y > 0)
        actual = np.where(live, np.sign(end-entry), 0)
        start, stop = [np.searchsorted(times, z, side="right") for z in (x, y)]
        paid = live & (stop > start)
        check(((stop-start)[live] <= 1).all(), "settlements")
        event, amount = np.zeros_like(x), np.zeros(len(x))
        event[paid] = times[start[paid]]
        amount[paid] = cash[start[paid]]
        denom = np.where(live, entry, np.nan)
        q.append(calls.assign(minutes=lag, received=r, entry_ms=x, entry=entry, end_ms=y, end=end,
                              e_flag=suspect[at], f_flag=suspect[at+30], event=event, actual=actual,
                              move=1e4*(end-entry)/denom, fee=1e4*amount/denom, turns=(entry+end)/denom))
    return pd.concat(q, ignore_index=True)


def expand(frame):
    out = []
    for name in RULES:
        pred = frame[name]
        issued = pred != 0
        hit = issued & pred.eq(frame.actual)
        base = frame.X.eq(frame.actual) & frame.X.ne(0)
        priced = issued & frame.move.notna()
        gross, fee = (frame.move*pred).where(priced), (frame.fee*pred).where(priced)
        out.append(frame.assign(rule=name, side=np.select([pred > 0, pred < 0], ["long", "short"], "none"),
                                pred=pred, n=1, issued=issued*1, correct=hit*1, diff_X=pred.ne(frame.X)*1,
                                fixed=(hit & ~base)*1, spoiled=(~hit & base)*1, priced=priced*1,
                                flat=(frame.actual.eq(0) & priced)*1, funded=(frame.event.ne(0) & priced)*1,
                                suspect=((frame.e_flag+frame.f_flag) > 0)*1, gross=gross, funding=fee,
                                net7=gross-fee-7*frame.turns, net15=gross-fee-15*frame.turns))
    return pd.concat(out, ignore_index=True)


def summary(data, monthly):
    fields = ["window", "minutes", "rule", "side"]+(["month"] if monthly else [])
    ids = pd.MultiIndex.from_tuples([(w, t, k, s)+((m,) if monthly else ())
                                    for w, months in WINDOWS.items() for t in LAGS for k in RULES
                                    for s in ("all", "long", "short") for m in (months if monthly else [None])],
                                   names=fields)
    g = pd.concat([data, data.assign(side="all")], ignore_index=True).groupby(fields)
    stats = g[COUNT].sum().reindex(ids, fill_value=0)
    stats["accuracy"] = stats.correct/stats.n
    stats["per_issued"] = stats.correct/stats.issued
    return stats.join(g[COST].mean()).reset_index()


def bootstrap(months):
    frame = months[(months.window == "primary") & (months.side == "all")]
    previous = pd.read_csv(HERE/"results/months.csv.gz")
    old = previous[(previous.window == "primary") & (previous.rule == "X") & (previous.calendar == "Swap")
                   & (previous.side == "all")]
    sample = np.random.Generator(np.random.PCG64(SEED)).integers(0, 30, size=(20_000, 30))
    w = np.eye(30, dtype=np.int32)[sample].sum(axis=1)
    matches = []
    for lag in (2, 5):
        z = frame[frame.minutes == lag]
        counts = z.pivot(index="month", columns="rule", values="correct").loc[MO[:30], RULES]
        n = z[z.rule == "Lead"].set_index("month").n.loc[MO[:30]].to_numpy()
        ref = old[old.minutes == lag].set_index("month").loc[MO[:30]]
        check((w@n > 0).all() and (w@ref.n.to_numpy() > 0).all(), "no empty draws")
        rates = pd.DataFrame((w@counts.to_numpy())/(w@n)[:, None], columns=RULES)
        overall = (counts.sum()/n.sum()).to_dict()
        rates["original_X"] = (w@ref.correct.to_numpy())/(w@ref.n.to_numpy())
        overall["original_X"] = ref.correct.sum()/ref.n.sum()
        for comparison in ("best", "X", "USD", "original_X"):
            controls = RULES[1:] if comparison == "best" else [comparison]
            champion = max(controls, key=overall.get)
            diff = rates.Lead-rates[controls].max(axis=1)
            lo, hi = diff.quantile([.0125, .9875])
            matches.append(dict(minutes=lag, comparison=comparison, leader=champion, rate=overall["Lead"],
                                baseline=overall[champion], diff=overall["Lead"]-overall[champion],
                                low=lo, high=hi, seed=SEED, draws=len(diff)))
    return pd.DataFrame(matches)


def waves(calls, path):
    population = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    rows = []
    links = []
    for window in WINDOWS:
        wave = population[population.window == window].sort_values("touch")
        touch, direction = wave.touch.to_numpy(), wave.side.to_numpy()
        z = calls[calls.window == window]
        d = z.d.to_numpy()
        check((np.diff(touch) >= M*60).all() and (np.diff(d) >= M*60).all(), "spacing")
        for lag in LAGS:
            received = d+lag*M
            for sec in (0, 59):
                end = touch+sec*1000
                idx = np.searchsorted(received, end-5*M, side="right")-1
                ok = (idx >= 0) & (received[idx] >= end-30*M)
                info = dict(window=window, minutes=lag, edge=sec)
                for j in np.flatnonzero(ok):
                    links.append(dict(**info, d=d[idx[j]], touch=touch[j], direction=direction[j],
                                      lead_s=(end[j]-received[idx[j]])//1000))
                for k in RULES:
                    side = z[k].to_numpy()
                    aligned = np.where(ok, side[idx]*direction, 0)
                    for group, mask in [("all", direction != 0), ("up", direction == 1), ("down", direction == -1)]:
                        v = aligned[mask]
                        rows.append(dict(**info, rule=k, group=group, n=len(v), covered=(v == 1).sum(),
                                         opposite=(v == -1).sum(), absent=(v == 0).sum(), missed=(v != 1).sum(),
                                         recall=(v == 1).mean()))
    save(pd.DataFrame(rows), path/"waves.csv")
    save(pd.DataFrame(links), path/"links.csv")


def pair(calls, prices):
    first = pd.read_csv(HERE/"lock/calls.csv")
    rows = []
    for w in WINDOWS:
        part = calls[calls.window.eq(w)]
        previous = first[first.Swap.eq(1) & first.window.eq(w)].d.to_numpy()
        gap = np.min(np.abs(part.d.to_numpy()[:, None]-previous), axis=1)
        y = prices[prices.window.eq(w)].pivot(index="d", columns="minutes", values="actual").loc[part.d]
        for name in RULES:
            x = part[name].to_numpy()
            a, b = ((x == y[i].to_numpy()) & (x != 0) for i in (2, 5))
            rows.append(dict(window=w, rule=name, n=len(part), same_slot=(gap == 0).sum(),
                             within_30min=(gap <= 30*M).sum(), distinct_from_X=(x != part.X).sum(),
                             both=(a & b).sum(), neither=(~a & ~b).sum(),
                             early_only=(a & ~b).sum(), late_only=(~a & b).sum()))
    return pd.DataFrame(rows)


def gates(totals, intervals, months):
    entries = []
    for lag in (2, 5):
        x = totals.query("window=='primary' and minutes==@lag and rule=='Lead'").set_index("side")
        bounds = intervals.query("minutes==@lag and comparison=='best'").iloc[0]
        monthly = months.query("window=='primary' and minutes==@lag and rule=='Lead' and side=='all'")
        failed = []
        if x.issued["all"] < 600:
            failed.append("frequency")
        if min(x.issued["long"], x.issued["short"]) < 100:
            failed.append("side_count")
        for direction in ("all", "long", "short"):
            if x.n[direction] < 1 or x.correct[direction]*10 < 7*x.n[direction]:
                failed.append(direction+"_accuracy")
        if not bounds.low > 0:
            failed.append("interval")
        entries.append(dict(minutes=lag, months_ge20=int((monthly.issued >= 20).sum()), failures=failed))
    return dict(rule="Lead", checks=entries, passed=not any(r["failures"] for r in entries))


def run(dest):
    verify("PULSE_CODE", "PULSE_LOCK", "PULSE_SCORE")
    calls = pd.read_csv(P/"lock/signals.csv")
    q = evaluate(calls)
    detailed = expand(q)
    totals, months = summary(detailed, False), summary(detailed, True)
    contrast = bootstrap(months)
    dest.mkdir()
    save(q, dest/"ledger.csv.gz")
    save(totals, dest/"summary.csv")
    save(months, dest/"months.csv.gz")
    save(contrast, dest/"intervals.csv")
    save(pair(calls, q), dest/"pairs.csv")
    waves(calls, dest)
    out = gates(totals, contrast, months)
    write_json(dest/"decision.json", out)
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
