"""Independently assign the signed score groups, then count all outcomes and resample months."""
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from scipy.special import expit

from .audit_source import HERE, S, E, M, write, require
from .audit_predict import vector, D
from .audit_market import agree
from .portable import keymap, rows

GROUPS = ("strong", "ordinary", "cold")


def assign(bars, flow):
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    grid = np.load(flow/"grid.npy", mmap_mode="r", allow_pickle=False)
    valid = grid[grid[:, -1] == 1]
    d = S+(valid[:, 0]+1)*M
    q = pd.Series(abs(valid[:, 4]), index=pd.to_datetime(d, unit="ms", utc=True))
    days = q.rolling("120D", closed="both")
    qualifiers = np.flatnonzero((q.to_numpy() != 0) & (days.count().to_numpy() >= 4097) &
                                (days.rank(ascending=False, method="max").to_numpy() <= 150))
    reference = keymap(rows("selective/lock/reference.csv.gz"), ("block", "d"))
    before = len(reference)
    lag = {int(r["d"]): r for r in rows("lag/inputs.csv.gz") if r["lag_input"] == "1"}
    calls = {int(r["d"]): r for r in rows("lock/calls.csv") if r["clock"] == "Q"}
    table = {int(r["d"]): r for r in rows("selective/lock/calls.csv")}
    threshold = keymap(rows("selective/lock/threshold.csv"), ("block", "side"))
    require(len(table) == len(calls) == len(lag) == 888 and len(threshold) == 12, "coverage")
    decisions = {}
    for model in json.loads((HERE/"lock/models.json").read_text())["blocks"]:
        start = model["start"]
        fit = model["fits"]["First"]
        ids = []
        for i in qualifiers:
            if start-541*D <= d[i] and d[i]+36*M <= start-D and (not ids or d[i]-d[ids[-1]] >= 60*M):
                ids.append(i)
        x = vector(p[:(start-S-D)//M], valid[ids])
        a = np.clip((x-np.array(fit["mean"]))/np.array(fit["scale"]), -4, 4)
        up, down = [expit(a @ f[1:]+f[0]) for f in (fit["up"], fit["down"])]
        scores = np.rint((up-down)*1e8).astype(int)
        for i, z in zip(ids, scores, strict=True):
            require(int(reference.pop((str(start), str(d[i])))["z"]) == z, "historical scale")
        for side in (-1, 1):
            pool = sorted([abs(int(z)) for z in scores if z*side > 0])
            n = len(pool)
            cut = pool[n-(n+3)//4] if n >= 40 else -1
            terms = Counter()
            for t, rec in calls.items():
                if int(rec["block"]) != start or int(rec["First"]) != side:
                    continue
                v, v_lag = abs(int(rec["z_First"])), abs(int(lag[t]["z"]))
                label = "cold" if n < 40 else "strong" if v > cut else "ordinary"
                ok = label == "strong" and lag[t]["status"] == "same" and v_lag > cut
                target = table.pop(t)
                require(all(target[k] == rec[k] for k in ("block", "window", "month", "First", "z_First")) and
                        target["status"] == lag[t]["status"] and target["z"] == lag[t]["z"] and
                        int(target["history"]) == n and int(target["ge"]) == sum(y >= v for y in pool) and
                        int(target["lag_ge"]) == sum(y >= v_lag for y in pool) and target["group"] == label and
                        int(target["still_strong"]) == int(ok), ("ranking", t))
                terms.update([label, "all"])
                terms["stale"] += int(ok)
                decisions[t] = (rec, label, ok)
            rule = threshold.pop((str(start), str(side)))
            require([int(rule[k]) for k in ("reference", "last", "threshold_exclusive", "n", "strong",
                    "cold", "lagged")] == [n, d[ids[-1]], cut, terms["all"], terms["strong"], terms["cold"],
                                             terms["stale"]], "threshold")
    require(not table and not reference and not threshold and len(decisions) == 888, "complete")
    return decisions, before


def ledger(decisions):
    book = defaultdict(Counter)
    settlements = {int(r["event_ms"]): Decimal(r["mark"])*100*Decimal(r["rate"])
                   for r in rows("../onset_clock/settlements.csv")}
    events = sorted(settlements)
    from bisect import bisect_right
    for r in rows("exact/times.csv.gz"):
        if r["clock"] != "Q":
            continue
        rec, group, same = decisions[int(r["d"])]
        pred, base = int(rec["First"]), int(rec["Base"])
        move, touch = int(r["actual"]), int(r["side_exact"])
        x, y = int(r["entry"]), int(r["end"])
        i = bisect_right(events, int(r["entry_ms"]))
        j = bisect_right(events, int(r["end_ms"]))
        cost = sum((settlements[t] for t in events[i:j]), Decimal(0))
        z = Counter(n=1, end_ok=int(pred == move), base_ok=int(base == move), resolved=int(touch != 0),
                    first_ok=int(pred == touch), base_first=int(base == touch), untouched=int(not touch),
                    timely=int(r["timely"]), strict=int(r["timely"] == "1" and pred == touch == move),
                    covered=int(r["covered"]), opposite=int(r["opposite"]), stale_keep=int(same),
                    funding_events=int(j > i))
        for fee in (7, 15):
            z[f"net{fee}_sum"] = ((y-x-cost)*pred*10000-fee*(x+y))/x
        for side in ("all", "long" if pred > 0 else "short"):
            for month in ("", r["month"]):
                book[(rec["window"], int(r["minutes"]), group, side, month)].update(z)
    return book


def check_summaries(totals):
    ratios = dict(end_rate=("end_ok", "n"), base_end_rate=("base_ok", "n"), first_all=("first_ok", "n"),
                  net7=("net7_sum", "n"), net15=("net15_sum", "n"), strict_rate=("strict", "n"),
                  first_rate=("first_ok", "resolved"), base_first_rate=("base_first", "resolved"))
    seen = set()
    for section in ("summary", "monthly"):
        for r in rows("selective/results/"+section+".csv"):
            k = r["window"], int(r["minutes"]), r["group"], r["side"], r.get("month", "")
            require(k not in seen, "duplicate result")
            seen.add(k)
            a = totals[k]
            for col in ("n end_ok base_ok resolved first_ok base_first untouched timely strict covered "
                        "opposite stale_keep funding_events net7_sum net15_sum").split():
                expected = None if col == "stale_keep" and k[2] != "strong" else a[col]
                require(agree(expected, r[col]), (col, k))
            for col, (top, bot) in ratios.items():
                require(agree(a[top]/a[bot] if a[bot] else None, r[col]), (col, k))
            if section == "summary":
                wave, months = (13418, 30) if k[0] == "primary" else (2479, 6)
                require(agree(a["n"]/months, r["per_month"]) and
                        agree(wave-a["covered"] if k[3] == "all" else None, r["missed"]), "opportunities")
    require(len(seen) == 684 and not (set(totals)-seen), "subgroups")
    return len(seen)


def intervals(totals):
    prng = np.random.default_rng(30122625)
    weights = np.array([np.bincount(prng.integers(30, size=30), minlength=30) for _ in range(20000)])
    months = sorted({k[4] for k in totals if k[0] == "primary" and k[4]})
    require(len(months) == 30, "months")
    for r in rows("selective/results/differences.csv"):
        delay = int(r["minutes"])
        g = "strong" if r["other"] == "Base" else "ordinary"
        hit = "base_first" if g == "strong" else "first_ok"
        def series(label, col):
            return np.array([totals[("primary", delay, label, "all", t)][col] for t in months])
        raw = np.column_stack([series("strong", "first_ok"), series("strong", "resolved"),
                               series(g, hit), series(g, "resolved")])
        a, b, c, d = raw.sum(axis=0)
        require([int(r[k]) for k in ("first_ok", "strong_n", "other_ok", "other_n")] == [a, b, c, d]
                and agree(100*(a/b-c/d), r["diff_pp"]), "paired point")
        p, q, s, t = (weights @ raw).T
        ok = (q*t) > 0
        diff = sorted((100*(p[ok]/q[ok]-s[ok]/t[ok])).tolist())
        require(len(diff)+int(r["dropped"]) == int(r["draws"]) == 20000 and int(r["seed"]) == 30122625, "draws")
        for k, rank in (("low_pp", 1), ("high_pp", 159)):
            ix, rem = divmod((len(diff)-1)*rank, 160)
            require(agree(diff[ix]+(diff[ix+1]-diff[ix])*rem/160, r[k]), (k, delay))


def run(bars, flow, out):
    assigned, count = assign(bars, flow)
    data = ledger(assigned)
    n = check_summaries(data)
    intervals(data)
    write(out, dict(history=count, gates=12, alerts=len(assigned), summaries=n, draws=20000, errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
