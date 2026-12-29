"""Contrast retrospective matching with an independently time-ordered negative control."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .base import HERE,OLD,WAVES,M,MAIN,SPANS,check,digest,verify,previous,dump,save
from .rank_grade import score,aggregate,FLAGS,SIDES
from .timing_waves import lookup

FOLDER=HERE/"rank-market"
CALENDAR=HERE/"chronology-lock"
METHODS=("P","Q","P60","Q60","U")
SEED=221232


def membership(roster):
    old=pd.read_csv(HERE/"timing-lock.csv")
    u=roster.t.isin(old.t)
    check(np.array_equal(roster.loc[u,"side"].to_numpy(),old.U_sent.to_numpy()) and u.sum()==1701,"old U")
    p=roster.arm.eq("P")
    q=roster.arm.eq("Q")
    kept=roster.kept.eq(1)
    return dict(P=p,Q=q,P60=p&kept,Q60=q&kept,U=u)


def dates():
    months=pd.date_range("2023-12","2026-12",freq="MS",inclusive="left").strftime("%Y-%m")
    return pd.MultiIndex.from_tuples([("primary" if i<30 else "recent",m) for i,m in enumerate(months)],
                                     names=["window","month"])


def metrics(frame,lag):
    tables=[]
    months=[]
    masks=membership(frame)
    for arm in METHODS:
        choose=masks[arm]
        for name,d in SIDES.items():
            data=frame[choose&frame.side.eq(d)] if d else frame[choose]
            for by,keys,out in [(["window"],["primary","recent"],tables),
                                (["window","month"],dates(),months)]:
                r=aggregate(data,by).reindex(keys)
                r[["n",*FLAGS]]=r[["n",*FLAGS]].fillna(0).astype(np.int64)
                r["accuracy"]=r.right/r.n.replace(0,np.nan)
                r["baseline"]=r.fade_right/r.n.replace(0,np.nan)
                out.append(r.reset_index().assign(method=arm,side=name,lag=lag))
    return pd.concat(tables,ignore_index=True),pd.concat(months,ignore_index=True)


def draws(a,b,idx):
    """a and b each contain [hits, trials], with one entry per UTC month."""
    p=a[idx].sum(1)
    q=b[idx].sum(1)
    valid=(p[:,1]>0)&(q[:,1]>0)
    check(valid.any(),"all months empty")
    delta=q[valid,0]/q[valid,1]-p[valid,0]/p[valid,1]
    lo,hi=np.quantile(delta,[.00625,.99375])
    return dict(lo=lo,hi=hi,usable=int(valid.sum()),empty=int((~valid).sum()))


def compare(months):
    idx=np.random.Generator(np.random.PCG64(SEED)).integers(30,size=(20000,30))
    out=[]
    for (window,lag,side),part in months.groupby(["window","lag","side"]):
        def sample(k):
            return part[part.method==k].sort_values("month")[["right","n"]].to_numpy()
        a,b=sample("P60"),sample("Q60")
        pa,pn=a.sum(0)
        qa,qn=b.sum(0)
        z=dict(window=window,lag=lag,side=side,p=pn,p_right=pa,q=qn,q_right=qa,
               p_rate=pa/pn,q_rate=qa/qn,delta=qa/qn-pa/pn)
        if side!="all" and window=="primary":
            check(len(a)==len(b)==30,"blocks")
            z.update(draws(a,b,idx))
        out.append(z)
    return pd.DataFrame(out)


def link(ledger):
    # Pair raw matched transitions only for attribution. P eligibility never depends on a later match.
    a=ledger.loc[ledger.arm=="P",["window","lag","side","t","clocks","block","right","kept"]]
    a=a.rename(columns={"t":"anchor","right":"p_right","kept":"p_kept"})
    b=ledger.loc[ledger.arm=="Q"]
    linked=b.merge(a,on=["window","lag","side","anchor","clocks","block"],validate="1:1",how="left")
    check(len(linked)==4384 and not linked.p_right.isna().any(),"incomplete matching")
    out=[]
    for (w,lag),part in linked.groupby(["window","lag"]):
        for name,d in SIDES.items():
            z=part[part.side.eq(d)] if d else part
            p,q=z.p_right,z.right
            out.append(dict(window=w,lag=lag,side=name,n=len(z),p_right=int(p.sum()),q_right=int(q.sum()),
                            both=int((p*q).sum()),neither=int(((1-p)*(1-q)).sum()),
                            p_only=int((p>q).sum()),q_only=int((q>p).sum()),age_median=z.age.median(),
                            kept_both=int((z.p_kept*z.kept).sum()),delta=(q-p).mean()))
    return pd.DataFrame(out)


def coverage(roster):
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","wave digest")
    truth=pd.read_csv(WAVES)
    truth=truth[truth.window.isin(SPANS)]
    check(len(truth)==15897,"test waves")
    masks=membership(roster)
    out=[]
    links=[]
    for arm in ("P60","Q60","U"):
        series=roster[masks[arm]]
        check(series.t.diff().dropna().ge(60*M).all(),"cooldown")
        for w,events in truth.groupby("window"):
            signals=series.loc[series.window==w]
            t=signals.t.to_numpy()
            d=signals.side.to_numpy()
            events=events.sort_values("touch")
            ref=events.side.to_numpy()
            for lag in MAIN:
                for offset in (0,59):
                    at=events.touch.to_numpy()+offset*1000
                    k,ok=lookup(t,lag,at)
                    side=np.zeros(len(events),int)
                    side[ok]=d[k[ok]]
                    valid=events.loc[ok,["window","touch","side"]].copy()
                    links.append(valid.assign(method=arm,lag=lag,edge=offset,t=t[k[ok]],signal=side[ok]))
                    for group,s in (("all",0),("up",1),("down",-1)):
                        mask=ref==s if s else ref!=0
                        n=int(mask.sum())
                        hits=int((mask&(side==ref)).sum())
                        wrong=int((mask&(side==-ref)).sum())
                        none=int((mask&(side==0)).sum())
                        check(n==hits+wrong+none,"partition")
                        out.append(dict(window=w,method=arm,lag=lag,edge=offset,group=group,total=n,
                                        aligned=hits,opposite=wrong,no_alert=none,missed=n-hits,recall=hits/n))
    return pd.DataFrame(out),pd.concat(links,ignore_index=True)


def reconcile(summary,cov):
    ref=pd.read_csv(HERE/"rank-results/stages.csv")
    now=summary.loc[summary.method.isin(["P","U"])].copy()
    now["stage"]=now.method.map(dict(P="passed",U="merged"))
    existing=now.merge(ref,on=["window","stage","side","lag"],validate="1:1")
    fields=[*FLAGS,"n","gross","funding","net","stress","fade_net","fade_stress"]
    check(len(existing)==24 and all(np.allclose(existing[k+"_x"],existing[k+"_y"],rtol=0,atol=1e-10)
          for k in fields),"P and U reconciliation")
    other=pd.read_csv(HERE/"timing-results/coverage.csv")
    both=cov.merge(other,on=["window","method","lag","edge","group"],validate="1:1")
    check(len(both)==24 and all(both[k+"_x"].equals(both[k+"_y"]) for k in
                              ["total","aligned","opposite","missed"]),"independent denominator")
    return len(existing),len(both)


def run(dest):
    verify("CHRONOLOGY_DESIGN","CHRONOLOGY_LOCK","CHRONOLOGY_INDEPENDENT","PAIR_MARKET",
           "PAIR_RESULTS","PAIR_CHECKS","TIMING_LOCK","TIMING_RESULTS")
    previous("settlements.csv")
    check(not dest.exists(),"new destination")
    roster=pd.read_csv(CALENDAR/"decisions.csv")
    base=pd.read_csv(FOLDER/"baseline.csv.gz").set_index("t")
    roster["fade60"]=base.loc[roster.t,"fade60"].to_numpy()
    roster["month"]=pd.to_datetime(roster.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    q=pd.read_csv(FOLDER/"days.csv")
    day=(q.records!=q.candle_trades).to_numpy()
    fees=pd.read_csv(OLD/"settlements.csv")
    with np.load(FOLDER/"first.npz",allow_pickle=False) as grid:
        data=dict(grid)
    frames=[]
    stats=[]
    calendar=[]
    for lag in MAIN:
        frame=score(roster,lag,data,day,fees)
        frames.append(frame)
        totals,monthly=metrics(frame,lag)
        stats.append(totals)
        calendar.append(monthly)
    ledger=pd.concat(frames,ignore_index=True)
    summary=pd.concat(stats,ignore_index=True)
    months=pd.concat(calendar,ignore_index=True)
    linked=link(ledger)
    contrasts=compare(months)
    waves,links=coverage(roster)
    prior,common=reconcile(summary,waves)
    main=contrasts[contrasts.lo.notna()]
    check(len(main)==4 and len(ledger)==8792 and len(months)==1080,"dimensions")
    count=int((main.lo>0).sum())
    facts=dict(four_lower_positive=count==4,above_zero=count,tests=4,confidence=.9875,
               seed=SEED,samples=20000,old_cells=prior,old_waves=common)
    for arm in ("P60","Q60","U"):
        base=summary.loc[summary.window.eq("primary")&summary.method.eq(arm)]
        both=base[base.side!="all"]
        facts[arm]=dict(count=bool((base.loc[base.side=="all","n"]>=600).all() and (both.n>=100).all()),
                        direction=bool((both.right*10>=both.n*7).all()))
    dest.mkdir()
    for table,name in [(ledger,"ledger.csv.gz"),(summary,"summary.csv"),(months,"monthly.csv"),
                       (linked,"matched.csv"),(contrasts,"contrasts.csv"),(waves,"coverage.csv"),
                       (links,"links.csv.gz")]:
        save(table,dest/name)
    dump(facts,dest/"facts.json")
    print(facts)


if __name__=="__main__":
    run(Path(sys.argv[1]))
