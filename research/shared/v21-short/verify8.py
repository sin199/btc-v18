"""Reconcile the reader table, episode totals, plan decisions and paired scenarios."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

KEY = ["period","venue","window","side"]


def equal(x,y):
    np.testing.assert_allclose(x,y,atol=1e-8,rtol=0,equal_nan=True)


def check(folder):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    def read(name):
        return pd.read_csv(folder/name,float_precision="round_trip")
    def index(name,extra=()):
        return read(name+".csv").set_index(KEY+list(extra),verify_integrity=True).sort_index()
    book = read("ledger.csv.gz")
    summary = index("summary")
    variants = index("variants",["rule"])
    runs = index("runs",["episode"])
    years = index("years",["year"])
    detail = index("concentration",["stage"])
    assert len(summary)==16 and len(variants)==112 and len(detail)==48
    for key,g in book.groupby(KEY):
        r = summary.loc[key]
        base = g[g.rule=="base"].set_index("t").sort_index()
        selected = base[base.chosen]
        assert selected.status.eq("fill").all()
        y = selected.funded
        first = ~selected.episode.duplicated()
        assert r.n==len(y) and r.segments==first.sum()
        equal([r.net,r["first"],r.all_trend,r.stress],
              [y.mean(),y[first].mean(),base.funded.mean(),selected.stress_funded.mean()])
        for fields in (years.loc[key],runs.loc[key]):
            assert fields.n.sum()==len(y)
            equal(fields.total.sum(), y.sum())
            equal(fields.total,fields.first_sum+fields.later_sum)
            equal(fields.first_sum.sum(),y[first].sum())
            equal(fields.later_sum.sum(),y[~first].sum())
            np.testing.assert_array_equal(fields.first_n+fields.later_n, fields.n)
        for stage, take in [("first",first),("later",~first),("all",np.ones(len(first),bool))]:
            d = detail.loc[(*key,stage)]
            s = selected[take]
            totals = s.groupby("episode").funded.sum()
            assert len(s)==d.n and d.segments==len(totals) and d.positive==(totals>0).sum()
            equal(d.net,s.funded.mean())
            for count in (1,2):
                left = ~s.episode.isin(totals.nlargest(count).index)
                equal(d["ex"+str(count)],s.loc[left,"funded"].mean())
        for name,z in g[g.chosen].groupby("rule"):
            v = variants.loc[(*key,name)]
            t = z.set_index("t").loc[y.index]
            assert len(t)==v.signals and v.trades+v.skipped==len(t) and v.missing==0
            assert v.skipped==(t.status=="skip").sum()
            equal(v.delta,v.timing+v.skipped_effect)
            equal(v.event,t.funded.sum()/len(t))
            equal(v.delta,(t.funded-y).mean())
            equal(v.stress_event,t.stress_funded.mean())
            if v.trades:
                equal(v.per_fill,v.event*len(t)/v.trades)

    ledger = book.query("period=='main' and window=='open' and chosen")
    wide = ledger.pivot(index=["venue","t"],columns="rule",values="funded")
    table = read("review.csv")
    table["t"] = pd.to_datetime(table["决策UTC"],utc=True).astype("int64")//1000000
    table["venue"] = table["交易所"].map({"币安":"bn","Bybit":"by"})
    table = table.set_index(["venue","t"],verify_integrity=True).sort_index()
    assert len(table)==390 and wide.index.equals(table.index)
    names = {"base":"基准","delay":"延迟","pull":"回踩","break":"突破",
             "invalid":"结构失效","reversal":"盈利后逆转","both":"先到退出"}
    for rule, label in names.items():
        np.testing.assert_allclose(wide[rule],table[label+"净基点"],atol=5.01e-5,rtol=0)
    count = ledger[ledger.rule=="base"].sort_values("t")
    order = count.groupby(["venue","episode"]).cumcount()+1
    count = count.assign(rank_in_run=order).set_index(["venue","t"]).sort_index()
    np.testing.assert_array_equal(table["段内第几次主时段入选"],count.rank_in_run)
    decisions = read("decision.csv")
    for d in decisions.itertuples():
        if d.metric=="missing":
            ok = d.value==0
        elif d.metric in ("coverage","segments") or d.metric.endswith("_valid"):
            ok = d.value>=d.threshold
        else:
            ok = d.value>0
        assert d.passed==ok
    print(f"Verified {len(summary)} comparisons, {len(variants)} variants and {len(table)} review rows.")
    print(f"{decisions.passed.sum()} of {len(decisions)} predeclared conditions met.")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    check(cli.parse_args().folder)
