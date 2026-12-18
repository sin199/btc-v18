"""Pre-registered comparisons on the common clock. A skipped opportunity earns zero."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from market import DAY, CROSS, EARLY, HISTORY, END, read
from replay import MODELS, export


def stats(g,basis):
    fills = g[g.status=="fill"]
    v = fills[basis]
    unknown = (g.status=="missing").sum()
    x = v.to_numpy()
    assert np.isfinite(x).all()
    order = np.sort(x)
    equity = np.r_[0.,x.cumsum()]
    wins,losses = v[v>0],v[v<0]
    return dict(grid=len(g),fills=len(v),missing=unknown,skips=(g.status=="skip").sum(),
        unknown_fees=fills.funded.isna().sum(),gross=fills.gross.mean(),net=fills.net.mean(),
        funded=fills.funded.mean(skipna=False),trade_bp=v.mean(),grid_bp=v.sum()/(len(g)-unknown),
        stress_bp=fills["stress" if basis=="net" else "stress_funded"].mean(),
        median=v.median(),win_rate=(v>0).mean(),payoff=-wins.mean()/losses.mean(),
        profit_factor=-wins.sum()/losses.sum() if len(losses) else np.nan,
        tail5=np.mean(order[:(len(x)+19)//20]) if len(x) else np.nan,
        ex_top3=np.mean(order[:-3]) if len(x)>3 else np.nan,
        drawdown=(np.maximum.accumulate(equity)-equity).max(),
        half=fills.half.sum(),ambiguous=fills.ambiguous.eq(True).sum())


def attribute(book,basis):
    # Use a common sample for additive effects. Preserve missing prices in the main table.
    data = book.copy()
    data["response"] = data[basis].mask(data.status=="skip",0.)
    piv = data.pivot(index="t",columns="model",values="response").dropna()
    raw = data[data.model=="Raw"].set_index("t").loc[piv.index]
    dt = pd.to_datetime(piv.index,unit="ms",utc=True)
    strata = [dt.year,dt.quarter,raw.regime,raw.raw_side]
    filled = data[data.model=="Team"].set_index("t").loc[piv.index,"status"].eq("fill")
    rate = filled.groupby(strata).transform("mean")
    matched = rate*piv.Raw
    # Every nonzero side is retained unchanged by qualification.
    assert np.isclose(matched.sum(),piv.Raw.groupby(strata).transform("mean")[filled].sum())
    gap = piv.Team-matched
    table = dict(common=len(piv),excluded=len(raw.index.symmetric_difference(data.t.unique())),
        raw=piv.Raw.mean(),gate=(piv.Gate-piv.Raw).mean(),wait=(piv.Wait-piv.Gate).mean(),
        exit=(piv.Team-piv.Wait).mean(),combined=piv.Team.mean(),random=matched.mean(),
        over_random=gap.mean(),direct_exit=(piv.DirectRisk-piv.Gate).mean())
    return table,piv.Team,filled,gap


def tests(net,taken,gap):
    size = (HISTORY-EARLY)//DAY
    days = (net.index-EARLY)//DAY
    assert len(net)==size*6 and np.array_equal(np.bincount(days),np.full(size,6))
    starts = np.random.default_rng(2103).integers(size,size=(10000,(size+29)//30))
    draw = ((starts[:,:,None]+np.arange(30))%size).reshape(len(starts),-1)[:,:size]
    def sample(x):
        return np.bincount(days,weights=x,minlength=size)[draw].sum(axis=1)
    for name,y,n in [("net_per_trade",net,taken),("gap_per_grid",gap,np.ones(len(gap)))]:
        den = sample(n)
        valid = den>0
        draws = sample(y)[valid]/den[valid]
        low,high = np.quantile(draws,[.0125,.9875])
        yield dict(test=name,estimate=y.sum()/n.sum(),lo=low,hi=high,valid=len(draws))


def score(path):
    trades = read(path/"trades.csv.gz")
    dates = pd.to_datetime(trades.t,unit="ms",utc=True)
    trades["year"] = dates.dt.year
    cuts = {"early":trades.period=="early","history":trades.period=="history",
            "transfer":trades.period=="transfer","bn_same":(trades.venue=="bn")&(trades.t>=CROSS)}
    summary,detail,delta = [],[],[]
    for period,mask in cuts.items():
        d = trades[mask]
        basis = "net" if period in ("transfer","bn_same") else "funded"
        assert len(d)%len(MODELS)==0
        for method,g in d.groupby("model"):
            row = dict(period=period,basis=basis,model=method)
            summary.append(dict(**row,**stats(g,basis)))
            if method!="Team":
                continue
            for by in ("year","regime","raw_side","reason"):
                for name,sub in g.groupby(by):
                    detail.append(dict(**row,by=by,group=name,**stats(sub,basis)))
        effects,net,taken,gap = attribute(d,basis)
        delta.append(dict(period=period,basis=basis,**effects))
        if period=="early":
            pairs = pd.DataFrame(tests(net,taken,gap))
    table = pd.DataFrame(summary)
    target = table.query("model=='Team'").set_index("period")
    primary = target.loc["early"]
    delay = table.query("period=='early' and model=='Delay'").iloc[0]
    checks = dict(intervals=(pairs.lo>0).all() and pairs.valid.min()>=9900,
        enough=primary.fills>=100,complete=target.missing.sum()==0 and
        target.loc[["early","history"],"unknown_fees"].sum()==0,
        ex_top3=primary.ex_top3>0,cost=primary.stress_bp>0,delay=delay.trade_bp>0,
        history=target.loc["history","funded"]>0,transfer=target.loc["transfer","net"]>0)
    verdict = pd.DataFrame([dict(**checks,candidate=all(checks.values()))])
    for name,x in [("summary",table),("details",pd.DataFrame(detail)),("effects",pd.DataFrame(delta)),
                   ("intervals",pairs),("verdict",verdict)]:
        if (path/(name+".csv")).exists():
            raise FileExistsError(name)
        export(x,path/(name+".csv"))
    print(pairs.to_string(index=False))
    print(verdict.to_string(index=False))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    score(cli.parse_args().results)
