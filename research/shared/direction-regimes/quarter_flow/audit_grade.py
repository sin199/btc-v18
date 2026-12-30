"""Second scoring engine. Accumulate integer counts, Decimal notionals and matched corrections."""
from collections import defaultdict, Counter
from decimal import Decimal
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from .audit_source import HERE, ROOT, read, require, write
from .audit_market import agree

RULES = "First Base Close WithQ AgainstQ WithP AgainstP Fade15 Fade60 Long Short".split()
RATIOS = dict(accuracy=("end_ok", "n"), first_accuracy=("first_ok", "resolved"),
              first_all=("first_ok", "n"), early_accuracy=("early_right", "eligible"),
              end_issued=("end_ok", "issued"), strict_all=("strict", "n"))
FINANCE = ["gross", "funding", "net7", "net15"]
TALLY = ("n issued priced funded flat missing end_ok resolved first_ok both unknown untouched "
         "fresh early_hit eligible early_right sustained strict opposite_end both_ok net7_pos "
         "net15_pos wave before_anchor").split()


def accum(ledger):
    book = defaultdict(lambda: defaultdict(Counter))
    cash = {int(r["event_ms"]): Decimal(r["mark"])*Decimal(r["rate"])*100
            for r in read(ROOT/"onset_clock/settlements.csv")}
    for row in ledger.itertuples(index=False):
        for model in ["X"] if row.clock == "Old" else RULES+["CloseBase", "Prior", "Agree"]:
            if not row.prior_block and model in ("Prior", "Agree"):
                continue
            side = int(getattr(row, model))
            label = {0: "none", 1: "long", -1: "short"}[side]
            sent = side != 0
            hit = sent and side == row.actual
            touch = sent and side == row.touch_side
            valid = row.end*row.entry > 0
            priced = sent and valid
            linked = sent and row.side_start == side
            z = dict(n=1, issued=int(sent), priced=int(priced), funded=int(priced and row.event > 0),
                     flat=int(priced and row.entry == row.end), missing=int(not valid), end_ok=int(hit),
                     resolved=int(row.touch_side != 0), first_ok=int(touch), both=int(row.state == "both"),
                     unknown=int(row.state == "unknown"), untouched=int(row.state == "untouched"),
                     fresh=row.fresh, early_hit=int(row.touch_side != 0 and row.first < 5), eligible=row.eligible,
                     early_right=int(touch and row.eligible), sustained=row.sustained,
                     strict=int(touch and row.sustained), opposite_end=int(row.actual*row.touch_side == -1),
                     both_ok=int(hit and touch), wave=int(linked),
                     before_anchor=int(linked and row.received <= row.anchor_start))
            if priced:
                rate = Decimal(10000)/row.entry
                z["gross"] = rate*side*(row.end-row.entry)
                z["funding"] = rate*side*cash.get(row.event, 0)
                for price in (7, 15):
                    cost = Decimal(price)*(row.entry+row.end)/row.entry
                    result = z["gross"]-z["funding"]-cost
                    z["net"+str(price)] = result
                    z["net"+str(price)+"_pos"] = int(result > 0)
            base = (row.clock, row.window, row.minutes)
            for group in ["all", label]:
                key = (*base, model, group)
                book["summary"][key].update(z)
                book["monthly"][(*key, row.month)].update(z)
                if row.clock == "Old":
                    continue
                if model == "First":
                    for status in ["all", "kept" if row.fresh else "cancel"]:
                        book["fresh"][(*base, status, group)].update(z)
                if row.prior_block and model in ("Prior", "First"):
                    for status in ["same_sample", "stable" if row.First == row.Prior else "changed"]:
                        book["transfer"][(*base, status, model, group)].update(z)
            if row.clock != "Old" and model in ("First", "Base", "Close", "Prior", "Agree", "CloseBase"):
                if model != "Agree" or sent:
                    k = (row.clock, row.window, row.block, row.minutes, model)
                    book["blocks"][k].update(z)
    return book


def global_report(book):
    checks = {}
    for tag, group in book.items():
        name = HERE/("results" if tag in ("summary", "monthly") else "reporting")
        tbl = pd.read_csv(name/(tag+".csv"+(".gz" if tag == "monthly" else "")))
        width = tbl.columns.get_loc("n")
        keys = tbl.columns[:width].tolist()
        require(not tbl.duplicated(keys).any(), tag)
        seen = set()
        for row in tbl.itertuples(index=False):
            k = tuple(row[:width])
            seen.add(k)
            a = group.get(k, Counter())
            for col in TALLY:
                require(a[col] == getattr(row, col), (k, col, a[col], getattr(row, col)))
            for col in FINANCE:
                ref = a[col]/a["priced"] if a["priced"] else None
                require(agree(ref, getattr(row, col)), (k, col, ref))
            for col, (n, d) in RATIOS.items():
                target = a[n]/a[d] if a[d] else None
                require(agree(target, getattr(row, col)), (k, col))
            hi = a["unknown"]+a["both"]
            for col, n in (("first_low", a["first_ok"]), ("first_high", a["first_ok"]+hi)):
                ref = n/(a["resolved"]+hi) if a["resolved"]+hi else None
                require(agree(ref, getattr(row, col)), (k, col))
        require(not [k for k in set(group)-seen if "none" not in k], ("missing keys", tag))
        checks[tag] = len(tbl)
    return checks


def deltas(ledger):
    changes = pd.read_csv(HERE/"reporting/changes.csv")
    parts = {k: g for k, g in ledger.groupby(["clock", "window", "minutes"])}
    for r in changes.itertuples():
        g = parts[r.clock, r.window, r.minutes]
        if r.control == "Prior":
            g = g[g.prior_block > 0]
        if r.side != "all":
            g = g[g[r.rule] == (1 if r.side == "long" else -1)]
        if r.metric == "first":
            g = g[g.touch_side != 0]
            y = g.touch_side.to_numpy()
        else:
            y = g.actual.to_numpy()
        x, b = g[r.rule].to_numpy(), g[r.control].to_numpy()
        now, then = ((x == y) & (y != 0)), ((b == y) & (y != 0))
        good = (x != b) & now
        loss = (x != b) & then
        require((r.n, r.hit, r.base_hit, r.changed, r.fixed, r.spoiled, r.neither) ==
                (len(g), now.sum(), then.sum(), (x != b).sum(), good.sum(), loss.sum(),
                 ((x != b) & ~good & ~loss).sum()), ("corrections", r.Index))
        require(agree(r.delta_pp, 100*(now.sum()-then.sum())/len(g) if len(g) else None), "difference")
    lags = pd.read_csv(HERE/"reporting/latency.csv")
    for r in lags.itertuples():
        code = "X" if r.clock == "Old" else "First"
        z = []
        for m in (r.fast, r.slow):
            g = parts[r.clock, r.window, m].sort_values("d")
            if r.side != "all":
                g = g[g[code] == (1 if r.side == "long" else -1)]
            z.append(g)
        a, b = z
        require(np.array_equal(a.d, b.d) and len(a) == r.n, "timeline")
        s, t, u, v = [i.to_numpy() for i in (a.touch_side, b.touch_side, a.actual, b.actual)]
        require((r.both_resolved, r.first_flip, r.end_flip) ==
                ((s*t != 0).sum(), (s*t == -1).sum(), (u*v == -1).sum()), "direction retention")
        f, h = [x[code].to_numpy() == x["actual" if r.metric == "end" else "touch_side"].to_numpy() for x in z]
        if r.metric == "strict":
            f, h = f & (a.sustained.to_numpy() > 0), h & (b.sustained.to_numpy() > 0)
        require((r.both, r.fast_only, r.slow_only, r.neither) ==
                ((f & h).sum(), (f & ~h).sum(), (~f & h).sum(), (~f & ~h).sum()), "delivery transition")
    return dict(changes=len(changes), latency=len(lags))


def infer(book):
    raw = book["monthly"]
    exact = book["summary"]
    months = sorted(set(k[-1] for k in raw if k[1] == "primary" and k[0] == "Q"))
    require(len(months) == 30, "main sample")
    idx = np.random.default_rng(30122611).choice(np.arange(30), size=(20000, 30))
    tests = {}
    for row in read(HERE/"results/intervals.csv"):
        n, tag = int(row["minutes"]), row["metric"]
        hit, total = ("first_ok", "resolved") if tag == "first" else ("end_ok", "n")
        rulers = RULES[1:] if row["compare"] == "best" else (
            RULES[1:]+["CloseBase"] if row["compare"] == "expanded" else [row["compare"]])
        group = [raw[("Q", "primary", n, "First", "all", k)] for k in months]
        sizes = np.array([k[total] for k in group])
        control, best = None, -1
        ds = []
        for control_name in rulers:
            val = np.array([g[hit]-raw[("Q", "primary", n, control_name, "all", mon)][hit]
                            for g, mon in zip(group, months, strict=True)])
            ds.append(val[idx].sum(axis=1))
            overall = sum(g[hit] for g in group)-val.sum()
            if overall > best:
                control, best = control_name, overall
        delta = np.minimum.reduce(ds)/sizes[idx].sum(axis=1)
        l, h = np.percentile(delta, [.625, 99.375])
        require(int(row["n"]) == sizes.sum() and row["best"] == control and
                int(row["draws"]) == len(delta) and int(row["empty"]) == 0 and
                agree(l, row["low"]) and agree(h, row["high"]) and
                agree(row["control"], best/sizes.sum()) and
                agree(row["rate"], sum(g[hit] for g in group)/sizes.sum()) and
                agree(row["diff"], float(row["rate"])-float(row["control"])), "resampling")
        if row["compare"] == "best":
            tests[f"beat_{tag}_{n}"] = bool(l > 0)
    for lag in [2, 5]:
        for side in ("long", "short", "all"):
            a = exact["Q", "primary", lag, "First", side]
            name = "frequency" if side == "all" else "both_sides"
            tests[name] = bool(tests.get(name, True) and a["issued"] >= (600 if side == "all" else 100))
            tests[f"first_{lag}_{side}"] = bool(a["resolved"] and a["first_ok"]/a["resolved"] >= .7)
            tests[f"end_{lag}_{side}"] = bool(a["n"] and a["end_ok"]/a["n"] >= .7)
    result = json.loads((HERE/"results/gate.json").read_text())
    fail = sorted(k for k in tests if not tests[k])
    require(tests == result["tests"] and fail == sorted(result["failed"]) and
            (not fail) == result["passed"], "threshold verification")
    return dict(tests=len(tests), failures=len(fail), draws=len(idx))


def run(dest):
    ledger = pd.read_csv(HERE/"results/joined.csv.gz", float_precision="round_trip")
    stats = accum(ledger)
    report = dict(aggregates=global_report(stats), diagnostics=deltas(ledger), bootstrap=infer(stats), errors=0)
    write(dest, report)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
