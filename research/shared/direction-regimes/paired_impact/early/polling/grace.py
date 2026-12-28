"""Dedicated sensitivity: one second after the boundary with one second publication lag."""
from pathlib import Path
import sys
import pandas as pd
from ...base import check,save
from ...independent import verify_files
from ...delivery import C,COST,measure
from ..waves import alerts,episodes,match
from .inbox import HERE
from .measure import groups,EVENTS


def prepare(quotes):
    verify_files(HERE,"RESTART")
    verify_files(HERE,"RESULTS")
    a = pd.read_csv(HERE/"restart/receipts.csv")
    b = alerts()
    fixed = b[b.method.isin(list("SOF"))]
    x = a.merge(fixed,on=["t","method","d"],validate="1:1").merge(pd.read_csv(quotes),on="t",validate="m:1")
    check(len(a)==len(x)==len(fixed) and (x.t+1000*x.lag).eq(x.received).all(),"complete")
    values = measure(x[C].to_numpy()[:,None,:],x.d.to_numpy())
    for name,v in values.items():
        x[name] = v.ravel()
    x["lead"] = x["first"]&~x.pre_move&x.hit_sec.between(300,1799)
    x["month"] = pd.to_datetime(x.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    return x.assign(batch=True,phase=0,scenario="grace",n=1)


def summary(x,keys):
    f = x.groupby(keys)
    g = f[["n",*EVENTS]].sum().join(f[COST].mean()).reset_index()
    g["accuracy"] = g.right/g.n
    return g


def transitions(x):
    reference = pd.read_csv(HERE/"counts/ledger.csv.gz")
    keys = ["method","t","window"]
    prior = x.set_index(keys).sort_index()
    items = []
    for mode in ["ready","late"]:
        other = reference[(reference.phase==0)&(reference.scenario==mode)].set_index(keys).sort_index()
        check(other.index.equals(prior.index),"same labels")
        delta = prior.lag-other.lag
        check(delta.isin([1] if mode=="ready" else [-299,1]).all(),"clock correction")
        a = pd.DataFrame(index=prior.index).assign(delta=delta,n=1)
        for key in ["right","first","lead","early"]:
            a[key+"_gain"] = prior[key]&~other[key]
            a[key+"_loss"] = ~prior[key]&other[key]
            a[key+"_both"] = prior[key]&other[key]
        items.append(a.reset_index().groupby(["window","method","delta"]).sum(numeric_only=True)
                     .drop(columns="t").reset_index().assign(reference=mode))
    return pd.concat(items,ignore_index=True)


def run(prices,out):
    data = prepare(prices)
    out.mkdir(parents=True,exist_ok=False)
    save(data,out/"ledger.csv.gz")
    save(summary(groups(data),["window","method","group"]),out/"summary.csv")
    save(summary(data,["window","method","month"]),out/"months.csv")
    save(transitions(data),out/"changes.csv")
    # Only compare batch receipt. Every message is preserved. No gate is reselected.
    rows = []
    waves = episodes()
    for (w,m),g in data.groupby(["window","method"]):
        e = waves[waves.window==w]
        side = e.side.to_numpy()
        for edge in (0,59):
            _,v = match(e.touch.to_numpy(),g.received.to_numpy(),g.d.to_numpy(),0,edge)
            for tag,mask in (("all",side!=0),("up",side==1),("down",side==-1)):
                yes = ((side==v)&mask).sum()
                rows.append(dict(window=w,method=m,edge=edge,group=tag,total=mask.sum(),aligned=yes,
                    opposite=((side==-v)&mask).sum(),absent=((v==0)&mask).sum(),
                    missed=mask.sum()-yes,recall=yes/mask.sum()))
    use = pd.DataFrame(rows)
    save(use,out/"waves.csv")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
