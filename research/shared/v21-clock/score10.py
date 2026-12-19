"""Compare same-slot cash flows, list changes, trend transitions and early exits."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from effects10 import STATES, FACTORS
from primary10 import primary
from market6 import read, save

KEY = ["period","window","side","venue"]
INDEX = ["period","t","side"]
CLOCKS = [("s000","early"),("s000","wait")]+[(s,"late") for s in STATES]


def full(folder):
    calendar = read(folder/"opportunities.csv.gz")
    book = read(folder/"ledger.csv.gz")
    tail = read(folder/"extension.csv.gz")
    if len(tail):
        book = pd.concat([book,tail],ignore_index=True)
    full_grid = calendar.merge(pd.DataFrame({"venue":["bn","by"]}),how="cross")
    keys = INDEX+["venue"]
    cols = [k for k in book if k not in full_grid or k in keys]
    data = full_grid.merge(book[cols],on=keys,how="left",validate="1:1")
    active = data.trend0|data.trend4
    assert len(book)==active.sum() and data.late_status.notna().equals(active)
    for factor in FACTORS:
        key = factor+"_effect"
        data[key] = data[key].where(active,0.)
    return data


def portfolio(g):
    # A skipped slot has zero cash flow. A required, unpriced fill stays missing.
    pay = pd.DataFrame({s+"_"+k:g[k+"_funded"].where(g[s],0.) for s,k in CLOCKS})
    good = pay.notna().all(axis=1)
    x,p = g.loc[good],pay.loc[good]
    totals = p.sum()
    effects = {f:x[f+"_effect"].sum(skipna=False) for f in FACTORS}
    a,b,c,z = (totals[k] for k in ["s000_early","s000_wait","s000_late","s111_late"])
    np.testing.assert_allclose(sum(effects.values()),z-c,atol=1e-8)
    yield "attribution",dict(slots=len(g),complete=len(x),entry=b-a,expiry=c-b,
                             **effects,reselect=z-c,total=z-a)
    for s,clock in CLOCKS:
        key = s+"_"+clock
        net = p.loc[x[s],key]
        yield "portfolios",dict(state=s,clock=clock,slots=len(g),complete=len(x),
                                selected=int(g[s].sum()),missing=int(pay[key].isna().sum()),
                                n=len(net),mean=net.mean(),win=(net>0).mean(),total=net.sum(),
                                per_slot=p[key].mean(),gross=x.loc[x[s],clock+"_gross"].mean(),
                                funding=x.loc[x[s],clock+"_funding"].mean())
    delta = 0.
    for name,mask,sign in [("kept",x.s000&x.s110,0),("removed",x.s000&~x.s110,-1),
                           ("added",~x.s000&x.s110,1)]:
        net = x.loc[mask,"late_funded"]
        delta += sign*net.sum()
        yield "changes",dict(group=name,n=len(net),mean=net.mean(),total=net.sum(),
                             contribution=sign*net.sum())
    np.testing.assert_allclose(delta,totals.s110_late-c,atol=1e-8)


def diagnostics(g):
    for name,mask in [("new",~g.trend0&g.trend4),("stays",g.trend0&g.trend4),
                      ("lost",g.trend0&~g.trend4)]:
        y = g.loc[mask,"late_funded"]
        yield "transitions",dict(trend=name,signals=len(y),n=y.count(),mean=y.mean(),total=y.sum())
    chosen = g.trend0 & g.fund0
    for stage,selected in [("first",chosen&~g.memory0),("repeat",g.s000),("all",chosen)]:
        x = g.loc[selected]
        for stays in (True,False):
            a = x.loc[x.trend4==stays]
            b = a.dropna(subset=["early_funded","wait_funded","late_funded"])
            yield "survival",dict(stage=stage,stays=stays,signals=len(a),n=len(b),
                                  early=b.early_funded.mean(),wait=b.wait_funded.mean(),
                                  late=b.late_funded.mean())
        for mode,flag in [("lost",~x.trend4),("protect",~x.trend4 & x.peak.eq(True))]:
            alt = x.early_funded.where(~flag,x.cut_funded)
            ok = x.early_funded.notna() & alt.notna()
            diff = (alt-x.early_funded)[ok]
            yield "exits",dict(stage=stage,mode=mode,signals=len(x),n=int(ok.sum()),
                               trigger=int((ok&flag).sum()),improved=int((diff>0).sum()),
                               base=x.early_funded[ok].mean(),changed=alt[ok].mean(),
                               delta=diff.mean(),total_delta=diff.sum(),
                               worst_base=x.early_funded[ok].min(),worst_changed=alt[ok].min())


def run(folder):
    tables = defaultdict(list)
    data = full(folder)
    for key,g in data.groupby(KEY,sort=False):
        fields = dict(zip(KEY,key,strict=True))
        for fn in (portfolio,diagnostics):
            for table,row in fn(g):
                tables[table].append(dict(**fields,**row))
        if key[:3]==("main","open",-1):
            risk,ci,tests = primary(g,key[-1])
            tables["risk"].append(risk)
            tables["ci"].extend(ci)
            tables["criteria"].extend(tests)
    for name,rows in tables.items():
        save(pd.DataFrame(rows),folder/(name+".csv"))
    failed = [x for x in tables["criteria"] if not x["passed"]]
    print(len(failed),"failed strategy conditions of",len(tables["criteria"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    run(cli.parse_args().folder)
