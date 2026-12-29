"""Separate changes in directional accuracy from candidate losses, using the locked controls."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .base import HERE,OLD,SPANS,MAIN,M,check,verify,previous,save,dump
from .rank_pack import ORIGIN,pull
from .grade import costs

STAGES=("raw","rejected","passed","local","merged","Z","matched","unmatched","controls")
SIDES={"all":0,"long":1,"short":-1}
FLOWS=("gross","funding","net","stress")
FLAGS=("missing","flat","suspect","day_mismatch","right","priced","charged","agree","silent",
       "fade_right","fade_priced","fade_charged")
CASH=(*FLOWS,*("fade_"+k for k in FLOWS))
DETAIL=("entry_ms","entry","end_ms","end","fade60",*FLAGS,*CASH)
BOOT=20000
SEED=221231


def score(roster,lag,grid,day,fees):
    """Zero quote pairs do not earn hits. Costs remain missing for unpriced and silent benchmarks."""
    t=roster.t.to_numpy()
    raw=t+1000*lag
    a,x=pull(grid,raw)
    b,y=pull(grid,raw+30*M)
    i=(raw-ORIGIN)//M
    d=roster.side.to_numpy()
    f=roster.fade60.to_numpy()
    missing=(x==0)|(y==0)
    delta=np.sign(y-x)
    cols=dict(entry_ms=a,entry=x,end_ms=b,end=y,missing=missing,flat=(~missing)&(delta==0),
              suspect=(grid["suspect"][i]|grid["suspect"][i+30])!=0,
              day_mismatch=day[i//1440]|day[(i+30)//1440],
              agree=d==f,silent=f==0,right=(~missing)&(delta*d>0),
              fade_right=(~missing)&(delta*f>0))
    cols.update(costs(x,y,a,b,d,fees))
    cols.update({"fade_"+k:v for k,v in costs(x,y,a,b,f,fees).items()})
    for k in FLAGS:
        cols[k]=cols[k].astype(np.int64)
    return roster.assign(**cols,lag=lag)


def filters(frame):
    p=frame.passed.eq(1)
    c=frame.control.gt(0)
    check((c==frame.status.eq("matched")).all() and frame.loc[c,"control"].is_unique,"control keys")
    pool=frame.t.isin(frame.loc[c,"control"])
    check(not (pool&p).any() and pool.sum()==c.sum(),"control mapping")
    return dict(raw=frame.t.gt(0),rejected=~p,passed=p,local=frame.local.eq(1),
                merged=frame.merged.eq(1),Z=frame.Z.eq(1),matched=c,unmatched=p&~c,controls=pool)


def aggregate(sample,by):
    g=sample.groupby(by,sort=True)
    return g.size().rename("n").to_frame().join(g[list(FLAGS)].sum()).join(g[list(CASH)].mean())


def stages(frame,lag):
    # Retain zero-count cells in both window and calendar summaries.
    sheets=[]
    monthly=[]
    calendar=pd.date_range("2023-12","2026-12",freq="MS",inclusive="left").strftime("%Y-%m")
    dates=pd.MultiIndex.from_tuples([("primary" if i<30 else "recent",m) for i,m in enumerate(calendar)],
                                   names=["window","month"])
    masks=filters(frame)
    for side,sign in SIDES.items():
        take=frame.side.eq(sign) if sign else masks["raw"]
        for name in STAGES:
            data=frame.loc[take&masks[name]]
            for groups,index,bag in [(["window"],list(SPANS),sheets),(["window","month"],dates,monthly)]:
                z=aggregate(data,groups).reindex(index)
                z[["n",*FLAGS]]=z[["n",*FLAGS]].fillna(0).astype(np.int64)
                z["right_rate"]=z.right/z.n.replace(0,np.nan)
                z["fade_rate"]=z.fade_right/z.n.replace(0,np.nan)
                bag.append(z.reset_index().assign(side=side,stage=name,lag=lag))
    return [pd.concat(v,ignore_index=True) for v in (sheets,monthly)]


def make_pairs(frame):
    key=["window","month","lag","block","side","clocks","t","control","local","merged","Z"]
    winners=frame.loc[frame.control.gt(0),[*key,*DETAIL]].reset_index(drop=True)
    refs=frame.set_index("t").loc[winners.control]
    check(np.array_equal(winners[["window","block","side","clocks"]],
                         refs[["window","block","side","clocks"]]),"comparability")
    check((refs.passed==0).all(),"control selection")
    result=pd.concat([winners,refs[["month",*DETAIL]].reset_index(drop=True).add_prefix("c_")],axis=1)
    result["gap_minutes"]=(result.t-result.control)//M
    result["difference"]=result.right-result.c_right
    check(result.gap_minutes.between(60,7*1440).all(),"match gap")
    return result


def interval(counts,delta,draws):
    den=counts[draws].sum(axis=1)
    num=delta[draws].sum(axis=1)
    use=den!=0
    check(use.any(),"no resamples")
    lo,hi=np.quantile(num[use]/den[use],[.00625,.99375],method="linear")
    return dict(lo=lo,hi=hi,resamples=int(use.sum()),empty=int((~use).sum()))


def paired(pairs):
    months=pd.date_range("2023-12","2026-06",freq="MS",inclusive="left").strftime("%Y-%m")
    draws=np.random.Generator(np.random.PCG64(SEED)).integers(len(months),size=(BOOT,len(months)))
    out=[]
    for (w,lag),part in pairs.groupby(["window","lag"]):
        for side,sign in SIDES.items():
            p=part[part.side.eq(sign)] if sign else part
            n=len(p)
            check(n>0,"missing group")
            z=dict(window=w,lag=lag,side=side,n=n,only_passed=int((p.difference==1).sum()),
                   only_control=int((p.difference==-1).sum()),both=int((p.right*p.c_right).sum()),
                   neither=int(((1-p.right)*(1-p.c_right)).sum()),delta=p.difference.mean(),
                   gap_min=int(p.gap_minutes.min()),gap_median=p.gap_minutes.median(),
                   gap_max=int(p.gap_minutes.max()),cross_month=int(p.month.ne(p.c_month).sum()))
            for prefix in ["","c_"]:
                z.update({prefix+k:int(p[prefix+k].sum()) for k in FLAGS})
                z.update({prefix+k:p[prefix+k].mean() for k in CASH})
                z[prefix+"rate"]=z[prefix+"right"]/n
            if w=="primary" and sign:
                g=p.groupby("month").difference.agg(["size","sum"]).reindex(months,fill_value=0)
                check(g["size"].sum()==n,"month block weight")
                z.update(interval(g["size"].to_numpy(),g["sum"].to_numpy(),draws))
            out.append(z)
    return pd.DataFrame(out)


def check_old(table):
    prior=pd.read_csv(HERE/"timing-results/summary.csv")
    prior=prior.loc[prior.lag.isin(MAIN)&prior.group.isin(SIDES)&prior.method.isin(["Z","U"])]
    keep=table.loc[table.stage.isin(["Z","merged"])].copy()
    keep["method"]=np.where(keep.stage=="Z","Z","U")
    m=keep.merge(prior.rename(columns={"group":"side"}),on=["window","method","lag","side"],validate="1:1")
    check(len(m)==len(keep)==len(prior)==24,"prior table")
    for k in ["n","right","priced","charged","flat",*FLOWS]:
        check(np.allclose(m[k+"_x"],m[k+"_y"],rtol=0,atol=1e-10,equal_nan=True),k)
    return len(m)


def run(dest):
    verify("PAIR_DESIGN","PAIR_LOCK","PAIR_MARKET","PAIR_ASSIGNMENT_AUDIT","TIMING_RESULTS")
    previous("settlements.csv")
    check(not dest.exists(),"fresh destination")
    folder=HERE/"rank-market"
    roster=pd.read_csv(HERE/"rank-lock/decisions.csv.gz")
    refs=pd.read_csv(folder/"baseline.csv.gz")
    check(roster.t.equals(refs.t) and roster.t.is_unique,"roster")
    roster["fade60"]=refs.fade60
    roster["month"]=pd.to_datetime(roster.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    q=pd.read_csv(folder/"days.csv")
    day=(q.records!=q.candle_trades).to_numpy()
    fees=pd.read_csv(OLD/"settlements.csv")
    with np.load(folder/"first.npz",allow_pickle=False) as data:
        grid=dict(data)
    reports=[]
    months=[]
    detail=[]
    for lag in MAIN:
        frame=score(roster,lag,grid,day,fees)
        summary,monthly=stages(frame,lag)
        reports.append(summary)
        months.append(monthly)
        detail.append(make_pairs(frame))
    table=pd.concat(reports,ignore_index=True)
    calendar=pd.concat(months,ignore_index=True)
    allpairs=pd.concat(detail,ignore_index=True)
    results=paired(allpairs)
    tests=results.loc[results.lo.notna()]
    check(len(tests)==4 and len(allpairs)==4386 and len(calendar)==1944,"design")
    facts=dict(stamps=len(roster),cases=len(roster)*len(MAIN),pairs=len(allpairs)//2,prior_cells=check_old(table),
               tests=len(tests),positive_lower=int((tests.lo>0).sum()),consistent=bool((tests.lo>0).all()),
               resamples=BOOT,seed=SEED,coverage=.9875)
    dest.mkdir()
    save(table,dest/"stages.csv")
    save(calendar,dest/"calendar.csv")
    save(allpairs,dest/"pairs.csv.gz")
    save(results,dest/"paired.csv")
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(Path(sys.argv[1]))
