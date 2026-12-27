"""Paired end-direction comparisons and descriptive diagnostics. No model refitting here."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.inputs import csv
from premium.files import check,dump
from premium.grade import calendar
from .features import CONTROL
from .model import METHODS
from .outcomes import ROOT, LAGS, KEY, SIDES, assemble, market_coverage, delays


SUMS = ("right early same opposite tie none missing flat abstain no_entry first_last both_early "
        "both_right both_same recover reverse changed priced positive funded flag").split()
BP = ["gross_bp","funding_bp","net_bp","stress_bp"]


def metrics(g):
    values = dict(n=len(g))
    values.update({k:int(g[k].sum()) for k in SUMS})
    values.update({k:float(g[k].mean()) for k in BP})
    for k in ("right","early","same","both_right","both_early"):
        values[k+"_rate"] = values[k]/len(g) if len(g) else np.nan
    return values


def reports(data):
    waves = pd.read_csv(ROOT.parent/"premium/market/waves.csv.gz")
    summary, groups, coverage = [], [], []
    for k,g in data.groupby(KEY,sort=True):
        ids = dict(zip(KEY,k,strict=True))
        g = g.sort_values("t")
        summary.append(dict(**ids, group="all", **metrics(g)))
        if ids["model"] not in METHODS:
            continue
        for s,d in (("long",1),("short",-1)):
            summary.append(dict(**ids,group=s,**metrics(g[g.direction==d])))
            summary.append(dict(**ids,group="from_"+s,**metrics(g[g.O==d])))
        summary.append(dict(**ids,group="unflagged",**metrics(g[~g.flag])))
        for block,part in g.groupby("block"):
            groups.append(dict(**ids,block=block,longs=int(part.direction.eq(1).sum()),**metrics(part)))
        coverage.extend(market_coverage(g,ids,waves))
    data = data.assign(n=1,long_n=data.direction.eq(1),short_n=data.direction.eq(-1),
                       long_right=data.direction.eq(1)&data.right,short_right=data.direction.eq(-1)&data.right)
    monthly = data.groupby(KEY+["month"])[["n","long_n","short_n","long_right","short_right",*SUMS]].sum()
    # All arms retain every time. Include even potential zero months for frequency and pairing.
    rows = []
    for key, g in monthly.groupby(level=KEY,sort=True):
        out = g.droplevel(KEY).reindex(calendar(key[0]),fill_value=0).rename_axis("month")
        out = out.reset_index().assign(**dict(zip(KEY,key,strict=True)))
        rows.append(out)
    return [pd.DataFrame(summary),pd.DataFrame(groups),pd.concat(rows,ignore_index=True),pd.DataFrame(coverage)]


def changes(data):
    tables = []
    for (w,p,lag), g in data.groupby(["window","panel","lag"]):
        sub = {name:f.set_index("t").sort_index() for name,f in g.groupby("model") if name in METHODS}
        for name,comp in [(name,"O") for name in METHODS[1:]]+[("X",v) for v in ["M","C","L","Z"]]:
            x,y = sub[name],sub[comp]
            check(x.index.equals(y.index),"matched clocks")
            changed = x.direction.ne(y.direction)
            for side,d in SIDES.items():
                use = y.direction.eq(d) if d else y.direction.ne(0)
                saved = int((use & x.right & ~y.right).sum())
                broke = int((use & y.right & ~x.right).sum())
                flips = int((changed & use).sum())
                check(saved+broke<=flips,"flip balance")
                tables.append(dict(window=w,panel=p,lag=lag,model=name,against=comp,from_side=side,
                                   n=int(use.sum()),flips=flips,saved=saved,broke=broke,unresolved=flips-saved-broke,
                                   delta=saved-broke,original_right=int((y.right&use).sum()),
                                   new_right=int((x.right&use).sum()),
                                   early_delta=int((x.early&use).sum()-(y.early&use).sum())))
    return pd.DataFrame(tables)


def paired(months):
    sample = months.query("panel=='H' and window=='primary'")
    draw = np.random.default_rng(27122617).integers(0,30,size=(20000,30))
    records = []
    for lag in LAGS:
        g = sample[sample.lag==lag]
        n = g.pivot(index="month",columns="model",values="n")
        hits = g.pivot(index="month",columns="model",values="right")
        check(n.nunique(axis=1).eq(1).all() and len(n)==30 and n.X.sum()==603,"common denominator")
        denominators = n.X.to_numpy()[draw].sum(axis=1)
        check((denominators>0).all(),"empty replicate")
        for ref in ("O","M","C","simple"):
            rivals = CONTROL if ref=="simple" else [ref]
            best = hits[rivals].sum().idxmax()
            x = hits.X.to_numpy()[draw].sum(axis=1)
            y = hits[rivals].to_numpy()[draw].sum(axis=1).max(axis=1)
            low,high = np.quantile((x-y)/denominators,[.00625,.99375])
            records.append(dict(lag=lag,against=ref,best=best,n=n.X.sum(),correct=hits.X.sum(),
                                reference=hits[best].sum(),delta=(hits.X.sum()-hits[best].sum())/n.X.sum(),
                                low=low,high=high,level=.9875,replicates=len(draw)))
    return pd.DataFrame(records)


def gates(summary, intervals):
    x = summary.query("panel=='H' and window=='primary' and model=='X' and group in ['all','long','short']")
    check(len(x)==6 and len(intervals)==8,"decision rows")
    tests = dict(count=bool((x.n>=np.where(x.group=='all',600,100)).all()),
                 accuracy=bool((x.right*10>=x.n*7).all()),
                 lower_bounds=bool(intervals[intervals.lag==180].low.gt(0).all()),
                 slow=bool(intervals[intervals.lag==360].delta.gt(0).all()))
    return dict(**tests,pass_all=all(tests.values()))


def run(dest):
    dest.mkdir()
    votes, data = assemble()
    s, blocks, months, waves = reports(data)
    intervals = paired(months)
    brief = gates(s, intervals)
    trace, timing = delays(votes)
    for filename, table in [("summary.csv",s),("blocks.csv",blocks),("monthly.csv.gz",months),
                            ("pairs.csv",intervals),("recall.csv",waves),("changes.csv",changes(data)),
                            ("ledger.csv.gz",data[data.model.isin(METHODS)]),
                            ("seconds.csv.gz",trace),("delay.csv",timing)]:
        csv(table,dest/filename)
    dump(brief,dest/"decision.json")
    view = s.query("panel=='H' and group=='all' and model in @METHODS")
    print(view[["window","lag","model","n","right","same","opposite","early","both_early","net_bp"]].to_string(index=False))
    print(intervals.to_string(index=False))
    print(brief)


if __name__=="__main__":
    run(Path(sys.argv[1]))
