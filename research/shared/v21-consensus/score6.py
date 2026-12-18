"""Registered contrasts between joint signals and strict funding disagreement."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from market6 import DAY, END, HISTORY, SLOT, VENUES, read, save

GROUPS = ("agree","split","flat","different")
KEY = ["period","window","venue"]
METRICS = ("agree_bp","gap_bp","loss_gap")


def measures(g):
    f = g[g.status=="fill"]
    value = f.funded
    assert np.isfinite(value).all()
    pnl = np.sort(value.to_numpy())
    cumulative = np.r_[0.,value.cumsum()]
    losses = value<=-100
    return dict(signals=len(g),fills=len(f),missing=len(g)-len(f),large_losses=losses.sum(),
                large_rate=losses.mean(),loss_rate=(value<0).mean(),win_rate=(value>0).mean(),
                direction_rate=(f.gross>0).mean(),gross=f.gross.mean(),fees_net=f.net.mean(),
                funding=f.funding.mean(),trade_bp=value.mean(),total_bp=value.sum(),
                stress_bp=f.stress_funded.mean(),delay_bp=f.delay_funded.mean(skipna=False),
                tail5=pnl[:(len(f)+19)//20].mean() if len(f) else np.nan,
                ex_top3=pnl[:-3].mean() if len(f)>3 else np.nan,
                drawdown=np.max(np.maximum.accumulate(cumulative)-cumulative))


def matched(g):
    """Standardize to agreement slot counts, retaining unsupported cells explicitly."""
    f = g[g.group.isin(GROUPS[:2]) & g.status.eq("fill")].copy()
    dt = pd.to_datetime(f.t,unit="ms",utc=True).dt
    f["year"],f["hour"] = dt.year,dt.hour
    f["large"] = f.funded<=-100
    cells = []
    for key,c in f.groupby(["year","hour","side"]):
        item = dict(zip(["year","hour","side"],key))
        for name in GROUPS[:2]:
            z = c[c.group==name]
            item[name] = len(z)
            item[name+"_bp"] = z.funded.mean()
            item[name+"_loss"] = z.large.mean()
        cells.append(item)
    available = [r for r in cells if r["agree"] and r["split"]]
    count = sum(r["agree"] for r in available)
    def compare(a,b):
        if not count:
            return np.nan
        return sum((r[a]-r[b])*r["agree"] for r in available)/count
    return cells,dict(matched=count,unsupported=sum(r["agree"] for r in cells)-count,
                      matched_gap_bp=compare("agree_bp","split_bp"),
                      matched_loss_gap=compare("split_loss","agree_loss"))


def sample_metrics(totals):
    def ratio(x,n):
        return np.divide(x,n,out=np.full_like(x,np.nan,dtype=float),where=n>0)
    a,ap,al,b,bp,bl = totals.T
    y = ratio(ap,a)
    return np.stack([y,y-ratio(bp,b),ratio(bl,b)-ratio(al,a)],axis=1)


def bootstrap(g):
    n = (END-HISTORY)//DAY
    np.testing.assert_array_equal(g.t,np.sort(np.r_[np.arange(HISTORY+SLOT,END,DAY),
                                                   np.arange(HISTORY+2*SLOT,END,DAY)]))
    totals = []
    for group in GROUPS[:2]:
        take = g.group.eq(group)&g.status.eq("fill")
        val = g.funded.where(take,0.)
        totals.extend([take,val,val<=-100])
    daily = np.stack(totals,axis=1).reshape(n,2,6).sum(axis=1)
    point = sample_metrics(daily.sum(axis=0,keepdims=True))[0]
    rng = np.random.default_rng(2106)
    starts = rng.integers(n,size=(10000,(n+27)//28))
    batches = []
    for chunk in np.array_split(starts,100):
        dates = ((chunk[:,:,None]+np.arange(28))%n).reshape(len(chunk),-1)[:,:n]
        batches.append(sample_metrics(daily[dates].sum(axis=1)))
    for name,value,samples in zip(METRICS,point,np.vstack(batches).T,strict=True):
        valid = samples[np.isfinite(samples)]
        lo,hi = np.quantile(valid,[1/120,119/120]) if len(valid) else (np.nan,np.nan)
        yield dict(metric=name,estimate=value,lo=lo,hi=hi,valid=len(valid))


def verdict(summary,effects,tests):
    flags = dict(intervals=(tests.lo>0).all(),valid=(tests.valid>=9900).all())
    for v in VENUES:
        s = summary[(summary.window=="open")&(summary.venue==v)].set_index(["period","group"])
        a,b = s.loc[("main","agree")],s.loc[("main","split")]
        e = effects[(effects.period=="main")&(effects.window=="open")&(effects.venue==v)].iloc[0]
        flags.update({v+"_enough":min(a.fills,b.fills)>=50,v+"_priced":a.missing+b.missing==0,
                      v+"_stress":a.stress_bp>0,v+"_delay":a.delay_bp>0,v+"_trimmed":a.ex_top3>0,
                      v+"_early":s.loc[("early","agree"),"trade_bp"]>0})
        if v=="by":
            flags["by_transfer"] = a.trade_bp>0 and e.gap_bp>0 and e.loss_gap>0
        else:
            np.testing.assert_allclose(tests.estimate,[a.trade_bp,e.gap_bp,e.loss_gap],atol=1e-8)
    return pd.DataFrame([dict(**flags,candidate=all(flags.values()))])


def calculate(book):
    rows,effects,groups,details = [],[],[],[]
    assert not book.duplicated(["venue","t","hours"]).any()
    for key,g in book.sort_values("t").groupby(KEY):
        tag = dict(zip(KEY,key))
        m = {k:measures(g[g.group==k]) for k in GROUPS}
        rows.extend(dict(**tag,group=k,**v) for k,v in m.items())
        a,b = m["agree"],m["split"]
        cells,controlled = matched(g)
        groups.extend(dict(**tag,**r) for r in cells)
        effects.append(dict(**tag,agree_bp=a["trade_bp"],gap_bp=a["trade_bp"]-b["trade_bp"],
                            loss_gap=b["large_rate"]-a["large_rate"],skip_split_bp=-b["total_bp"],
                            **controlled))
        if key==("main","open","bn"):
            tests = pd.DataFrame(bootstrap(g))
        core = g[g.group.isin(GROUPS[:2])].copy()
        dt = pd.to_datetime(core.t,unit="ms",utc=True).dt
        core["year"],core["hour"] = dt.year,dt.hour
        for field in ("year","hour","side"):
            for (name,label),sub in core.groupby(["group",field]):
                details.append(dict(**tag,group=name,field=field,label=label,**measures(sub)))
    summary,contrast = pd.DataFrame(rows),pd.DataFrame(effects)
    return dict(summary=summary,contrasts=contrast,cells=pd.DataFrame(groups),
                details=pd.DataFrame(details),intervals=tests,verdict=verdict(summary,contrast,tests))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    folder = cli.parse_args().results
    if not __debug__:
        raise RuntimeError("Enable assertions")
    output = calculate(read(folder/"trades.csv.gz"))
    for key,data in output.items():
        save(data,folder/(key+".csv"))
    print(output["intervals"].to_string(index=False))
    print(output["verdict"].to_string(index=False))
