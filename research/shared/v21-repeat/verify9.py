"""Reconcile exported tables independently from score9 and review9."""
from pathlib import Path
from argparse import ArgumentParser

import numpy as np
import pandas as pd

KEY = ["period","shift","window","side","venue"]


def eq(x,y,atol=1e-8):
    np.testing.assert_allclose(x,y,atol=atol,rtol=0,equal_nan=True)


def verify(folder):
    if not __debug__:
        raise RuntimeError("Use assertions")
    def read(path):
        return pd.read_csv(folder/path,float_precision="round_trip")
    s = read("summary.csv").set_index(KEY,verify_integrity=True)
    v = read("variants.csv").set_index(KEY+["rule"],verify_integrity=True)
    g = read("groups.csv").set_index(KEY+["stage","axis","label"],verify_integrity=True).sort_index()
    p = read("pairs.csv")
    b = read("ledger.csv.gz")
    c = read("comparisons.csv")
    assert len(s)==32 and len(v)==160
    for key,block in b.groupby(KEY):
        picked = block[block.chosen & (block.rule=="base")]
        later = picked[picked.prior>0]
        row = s.loc[key]
        assert row.n==len(later) and later.status.eq("fill").all()
        grouped = later.groupby("episode").funded
        eq(row.equal_episodes,grouped.mean().mean())
        eq(row.ex_two,later[~later.episode.isin(grouped.sum().nlargest(2).index)].funded.mean())
        eq(row.net,later.funded.mean())
        eq(row.second,later[later.prior==1].funded.mean())
        eq(row.third_plus,later[later.prior>1].funded.mean())
        for stage, take in (("first",picked.prior==0),("repeat",picked.prior>=1),
                            ("second",picked.prior==1),("third_plus",picked.prior>1)):
            part = picked[take]
            line = g.loc[(*key,stage,"all","all")]
            assert len(part)==line.n and part.episode.nunique()==line.segments
            eq(part.funded.mean(),line.net)
            for axis in ("phase","year"):
                if len(part):
                    series = g.loc[(*key,stage,axis)]
                    assert series.n.sum()==line.n
                    eq(series.total.sum(),part.funded.sum())
        for name,f in block[block.chosen & (block.prior>0)].groupby("rule"):
            r = v.loc[(*key,name)]
            eq(r.net,f.funded.mean())
            eq(r.delta,r.benefit_losses+r.effect_winners)
            eq(r.delta,r.net-row.net)
        edges = p[p.t.isin(later.t)]
        z = block[block.rule=="base"].set_index("t").funded
        assert len(edges)==row.edges and edges.t.nunique()==row.matched
        if len(edges):
            other = edges.control_t.map(z).groupby(edges.t).mean()
            eq(row.gap,(z.loc[other.index]-other).mean())
            eq(row.control,other.mean())
            weights = edges.weight.groupby(edges.control_t).sum()/len(other)
            eq(row.effective_controls,1/(weights**2).sum())
            export = c[(c.venue==key[-1]) & c.t.isin(later.t)].set_index("t")
            eq(export.control.reindex(other.index),other)
            eq(export.delta.reindex(other.index),z.loc[other.index]-other)
    main = b.query("period=='main' and side==-1 and window=='open' and chosen")
    wide = main.pivot(index=["venue","t"],columns="rule",values="funded")
    review = read("review.csv")
    review["venue"] = review["交易所"].map({"币安":"bn","Bybit":"by"})
    review["t"] = pd.to_datetime(review["决策UTC"],utc=True).astype("int64")//1000000
    review = review.set_index(["venue","t"],verify_integrity=True).sort_index()
    assert review.index.equals(wide.index) and len(review)==372
    for name,label in [("base","基准"),("delay","延迟"),("fail","止损"),("protect","回撤保护"),("both","合并退出")]:
        eq(review[label+"净基点"],wide[name],.00005001)
    primary = main[main.rule=="base"].set_index(["venue","t"]).sort_index()
    eq(review["第几次入选"],primary.prior+1)
    eq(review["含在其中的资金费基点"],primary.funding,.00005001)
    detail = c.query("period=='main' and window=='open' and side==-1").set_index(["venue","t"])
    eq(review["配对差基点"],detail.delta.reindex(review.index),.00005001)
    checks = read("decision.csv")
    assert len(checks)==42
    for item in checks.itertuples():
        cutoff = {"segments":15,"coverage":.70}.get(item.metric)
        if item.metric.endswith("_valid"):
            cutoff = 9900
        if item.metric=="missing":
            passed = item.value==0
        else:
            passed = item.value>=cutoff if cutoff is not None else item.value>0
        assert item.passed==passed
    print(f"Reconciled {len(s)} summaries, {len(v)} variants and {len(review)} Chinese review rows.")
    print(f"Strategy conditions not met: {(~checks.passed).sum()}.")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    verify(cli.parse_args().folder)
