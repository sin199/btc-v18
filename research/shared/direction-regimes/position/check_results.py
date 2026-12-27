"""Recount signed price outcomes from the fixed votes. No score functions or model imports."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from premium.files import check, dump
from .source import ROOT, verify

METHODS = list("OCMXLZ")
SIMPLE = ["long", "short", "move15", "reverse15", "move1", "reverse1",
          "flow", "reverse_flow", "gap", "reverse_gap"]
KEY = ["window", "panel", "lag", "model"]
COUNTS = ("right early same opposite tie none missing flat abstain no_entry first_last "
          "both_early both_right both_same recover reverse changed priced positive funded flag").split()
COST = ["gross_bp", "funding_bp", "net_bp", "stress_bp"]


def read(name):
    return pd.read_csv(ROOT / "results" / name, float_precision="round_trip")


def controls(v):
    x = pd.read_csv(ROOT / "locked/features.csv.gz", float_precision="round_trip")
    x = x[x.version == "X"].set_index("t").loc[v.index]
    check(np.array_equal(np.sign(v.orig), v.O) and v.O.abs().eq(1).all(), "original direction")
    check(v.long.eq(1).all() and v.short.eq(-1).all(), "constant controls")
    for name, reverse, field, good in [
        ("move15", "reverse15", "r15", True), ("move1", "reverse1", "r1", True),
        ("flow", "reverse_flow", "f30", x.prices == 1), ("gap", "reverse_gap", "size_gap", x.metrics == 1)
    ]:
        sign = np.where(good, np.sign(x[field] * v.O), 0)
        check(np.array_equal(sign, v[name]) and np.array_equal(-sign, v[reverse]), name)


def classify(d, a, b, pre, hit, side):
    """Inputs on the complete price tape. A draw, abstention or simultaneous hit is never a win."""
    active = d != 0
    result = d * (b-a)
    reached = (hit >= 0) & (hit < 1800)
    first = d * side
    yes = reached & (first > 0)
    no = reached & (first < 0)
    win = result > 0
    return dict(direction=d, abstain=~active, priced=active, right=win, flat=a == b,
                same=yes, opposite=no, tie=active & reached & (first == 0), none=active & ~reached,
                early=(pre < 0) & (hit >= 300) & yes & win, first_last=win & yes,
                recover=no & win, reverse=yes & (result < 0), missing=a <= 0, no_entry=active & (a <= 0))


def reconstruct(v, ledger):
    order = pd.MultiIndex.from_product([v.index, [180, 360]], names=["t", "lag"])
    refs = ledger[ledger.model == "O"].set_index(["t", "lag"]).loc[order]
    check(len(refs) == 3440 and len(ledger) == len(refs) * 6, "complete two-lag panel")
    ref = refs.reset_index()
    a, b, pre, hit, side = [ref[name].to_numpy() for name in ("entry", "end", "pre_sec", "hit_sec", "first_side")]
    check((a > 0).all() and (b > 0).all() and ref.full.eq(1).all() and (hit < 1800).all(), "priced")
    common = v.loc[ref.t, ["window", "panel", "block", "O"]].reset_index()
    common["month"] = pd.to_datetime(common.t, unit="ms", utc=True).dt.strftime("%Y-%m")
    common[["lag", "flag", "funded"]] = ref[["lag", "flag", "funded"]]
    funding = (ref.funding_bp * common.O).to_numpy()
    arms = []
    for name in METHODS + SIMPLE:
        d = v.loc[common.t, name].to_numpy()
        r = classify(d, a, b, pre, hit, side)
        for field in ("right", "early", "same"):
            r["both_" + field] = np.repeat(r[field].reshape(-1, 2).all(axis=1), 2)
        r["gross_bp"] = np.where(d, (b-a) * d * 10000 / a, np.nan)
        r["funding_bp"] = np.where(d, d * funding, np.nan)
        for key, cost in [("net_bp", 7), ("stress_bp", 15)]:
            r[key] = r["gross_bp"] - r["funding_bp"] - cost * (a+b) / a
        r["positive"] = r["net_bp"] > 0
        row = common.assign(**r, model=name, changed=d != common.O, n=1,
                            long_n=d == 1, short_n=d == -1, long_right=(d == 1) & r["right"],
                            short_right=(d == -1) & r["right"])
        if name in METHODS:
            truth = ledger[ledger.model == name].sort_values(["t", "lag"]).reset_index(drop=True)
            for key in [*KEY, "block", "t", "month", "O", "direction", *COUNTS]:
                check(np.array_equal(row[key], truth[key]), (name, key))
            np.testing.assert_allclose(row[COST], truth[COST], atol=1e-8, rtol=0)
        arms.append(row)
    return pd.concat(arms, ignore_index=True)


def compare(actual, book, keys):
    check(not book.duplicated(keys).any(), "duplicate rows")
    a = actual.set_index(keys).sort_index()
    b = book.set_index(keys).sort_index()
    check(a.index.equals(b.index) and set(a) == set(b), "exact labels " + str(keys))
    for k in b:
        if k in COST or k.endswith("_rate"):
            np.testing.assert_allclose(a[k], b[k], atol=1e-8, rtol=0, err_msg=k)
        else:
            check(np.array_equal(a[k], b[k]), (keys, k))
    return len(b)


def summarize(rows, field):
    g = rows.groupby(KEY + [field])
    s = g[["n", *COUNTS]].sum().join(g[COST].mean())
    if field == "block":
        s["longs"] = g.long_n.sum()
    for tag in ("right", "early", "same", "both_right", "both_early"):
        s[tag + "_rate"] = s[tag] / s.n
    return s.reset_index()


def flips(core):
    cols = ["window", "panel", "lag", "t"]
    desc = ["direction", "right", "early"]
    by = {k: f.set_index(cols)[desc].sort_index() for k, f in core.groupby("model")}
    out = []
    for model, prior in [(k, "O") for k in "CMXLZ"] + [("X", k) for k in "MCLZ"]:
        new, old = by[model], by[prior]
        diff = new.right.astype(int) - old.right.astype(int)
        row = pd.DataFrame(dict(n=1, flips=new.direction != old.direction, saved=diff > 0,
                                broke=diff < 0, delta=diff, original_right=old.right, new_right=new.right,
                                early_delta=new.early.astype(int)-old.early.astype(int)))
        row["unresolved"] = row.flips & (diff == 0)
        for s, keep in [("all", old.direction != 0), ("long", old.direction == 1), ("short", old.direction == -1)]:
            out.append(row[keep].groupby(level=cols[:-1]).sum().reset_index().assign(
                model=model, against=prior, from_side=s))
    return pd.concat(out, ignore_index=True)


def paired(monthly):
    samples = np.random.default_rng(27122617).integers(30, size=(20000, 30))
    weights = np.stack([np.bincount(draw, minlength=30) for draw in samples])
    published = read("pairs.csv").set_index(["lag", "against"])
    check(len(published) == 8 and published.index.is_unique, "eight intervals")
    lower, slow = [], []
    for lag in [180, 360]:
        subset = monthly[(monthly.panel == "H") & (monthly.window == "primary") & (monthly.lag == lag)]
        m = subset.pivot(index="month", columns="model", values="right").sort_index()
        sizes = subset.pivot(index="month", columns="model", values="n").sort_index()
        check(len(m) == 30 and sizes.X.sum() == 603 and sizes.nunique(axis=1).max() == 1, "calendar")
        boot = weights @ m.to_numpy()
        denom = weights @ sizes.X.to_numpy()
        top = m.sum()
        for ref in ["O", "M", "C", "simple"]:
            pool = SIMPLE if ref == "simple" else [ref]
            name = max(pool, key=lambda k: top[k])
            gap = (boot[:, m.columns.get_loc("X")] - np.max(boot[:, m.columns.get_indexer(pool)], axis=1))
            lo, hi = np.percentile(gap / denom, [0.625, 99.375])
            delta = (top.X - top[name]) / 603
            p = published.loc[lag, ref]
            check((p.best, p.n, p.correct, p.reference, p.replicates) ==
                  (name, 603, top.X, top[name], len(weights)), (ref, "reference"))
            np.testing.assert_allclose([lo, hi, delta, .9875], [p.low, p.high, p.delta, p.level], atol=1e-12, rtol=0)
            (lower if lag == 180 else slow).append(float(lo if lag == 180 else delta))
    return min(lower) > 0, min(slow) > 0


def audit(dest):
    verify("PLAN", "LOCK", "RESULTS")
    v = pd.read_csv(ROOT/"locked/votes.csv.gz").set_index("t").sort_index()
    check(v.index.is_unique and len(v) == 1720, "roster")
    controls(v)
    rows = reconstruct(v, read("ledger.csv.gz"))
    core = rows[rows.model.isin(METHODS)]
    parts = [rows.assign(group="all"), core[~core.flag].assign(group="unflagged")]
    for k, label in [(1, "long"), (-1, "short")]:
        parts.append(core[core.direction == k].assign(group=label))
        parts.append(core[core.O == k].assign(group="from_" + label))
    summary = summarize(pd.concat(parts, ignore_index=True), "group")
    bymonth = rows.groupby(KEY + ["month"])[
        ["n", "long_n", "short_n", "long_right", "short_right", *COUNTS]].sum().reset_index()
    result = dict(ledger=len(core), directions_and_controls=len(rows), signs=len(SIMPLE)*len(v),
                  summary=compare(summary, read("summary.csv"), KEY+["group"]),
                  monthly=compare(bymonth, read("monthly.csv.gz"), KEY+["month"]),
                  blocks=compare(summarize(core, "block"), read("blocks.csv"), KEY+["block"]),
                  changes=compare(flips(core), read("changes.csv"), KEY+["against", "from_side"]))
    lower, slow = paired(bymonth)
    trial = summary[(summary.panel == "H") & (summary.window == "primary") &
                    (summary.model == "X") & summary.group.isin(["all", "long", "short"])]
    check(len(trial) == 6, "two delays and both sides")
    enough = all(r.n >= (600 if r.group == "all" else 100) for r in trial.itertuples())
    hits = all(r.right >= (7*r.n+9)//10 for r in trial.itertuples())
    decision = dict(count=enough, accuracy=hits, lower_bounds=lower, slow=slow,
                    pass_all=enough and hits and lower and slow)
    check(decision == json.loads((ROOT/"results/decision.json").read_text()), "decision mismatch")
    result.update(decision=decision, pairs=8, replicates=20000)
    dump(result, dest)
    print(result)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
