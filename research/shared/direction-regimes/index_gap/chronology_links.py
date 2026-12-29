"""Join the two published comparisons on a common P for descriptive attribution only."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .audit_grade import rows
from .base import HERE,verify,check,dump,save


def join():
    early=pd.read_csv(HERE/"rank-results/pairs.csv.gz")
    now=pd.read_csv(HERE/"chronology-results/ledger.csv.gz")
    ids=["t","window","block","side","clocks","lag"]
    p=now.loc[now.arm.eq("P"),[*ids,"right","kept"]]
    l=early[[*ids,"right","control","c_right","gap_minutes"]].rename(
        columns={"control":"earlier","c_right":"earlier_right","gap_minutes":"minutes_before"})
    q=now.loc[now.arm.eq("Q"),[*ids,"anchor","right","age","kept"]].rename(
        columns={"t":"later","anchor":"t","right":"later_right","age":"minutes_after","kept":"later_kept"})
    u=p.merge(l,on=[*ids,"right"],how="left",validate="1:1").merge(q,on=ids,how="left",validate="1:1")
    check(len(u)==4408 and u.earlier.notna().sum()==4386 and u.later.notna().sum()==4384,"common anchors")
    for k in ("earlier","earlier_right","minutes_before","later","later_right","minutes_after","later_kept"):
        u[k]=u[k].astype("Int64")
    u["complete"]=(u.earlier.notna()&u.later.notna()).astype(int)
    return u


def summarize(data):
    out=[]
    for (w,lag),window in data.groupby(["window","lag"]):
        for s,label in [(0,"all"),(1,"long"),(-1,"short")]:
            z=window[window.side.eq(s)] if s else window
            closed=z[z.complete==1]
            out.append(dict(window=w,lag=lag,side=label,passes=len(z),earlier=z.earlier.count(),
                            later=z.later.count(),n=len(closed),earlier_right=int(closed.earlier_right.sum()),
                            right=int(closed.right.sum()),later_right=int(closed.later_right.sum())))
    return pd.DataFrame(out)


def audit(dest):
    # Recompute all three direction outcomes by integer price lookup, independent of the data frame joins.
    decisions={}
    for r in rows(HERE/"rank-lock/decisions.csv.gz"):
        if r["passed"]=="1":
            decisions[int(r["t"])]=r
    later={int(r["anchor"]):int(r["t"]) for r in rows(HERE/"chronology-lock/decisions.csv") if r["arm"]=="Q"}
    counts={}
    with np.load(HERE/"rank-market/first.npz",allow_pickle=False) as source:
        price=source["price"].tolist()
        delay=source["delay"].tolist()
    def outcome(t,d,lag):
        i=(t-1701388800000)//60000+lag//60
        return int(delay[i]<10000 and delay[i+30]<10000 and d*(price[i+30]-price[i])>0)
    observed=set()
    for item in rows(dest/"anchors.csv.gz"):
        t=int(item["t"])
        lag=int(item["lag"])
        check((t,lag) not in observed and lag in (180,360),"key")
        observed.add((t,lag))
        original=decisions[t]
        check(all(original[k]==item[k] for k in ("block","side","window","clocks")),"anchor")
        first=int(original["control"])
        final=later.get(t,0)
        d=int(original["side"])
        check(int(item["right"])==outcome(t,d,lag),"original")
        for tag,col,mark in (("earlier","minutes_before",first),("later","minutes_after",final)):
            if mark:
                check(int(item[tag])==mark and int(item[tag+"_right"])==outcome(mark,d,lag)
                      and abs(t-mark)//60000==int(item[col]),tag)
            else:
                check(item[tag]==item[tag+"_right"]==item[col]=="","missing "+tag)
        full=bool(first and final)
        check(int(item["complete"])==int(full),"status")
        for side in ("all","long" if d>0 else "short"):
            c=counts.setdefault((original["window"],lag,side),Counter())
            c["passes"]+=1
            c["earlier"]+=int(first>0)
            c["later"]+=int(final>0)
            if full:
                c["n"]+=1
                c["right"]+=outcome(t,d,lag)
                c["earlier_right"]+=outcome(first,d,lag)
                c["later_right"]+=outcome(final,d,lag)
    check(len(observed)==len(decisions)*2,"all original times")
    for row in rows(dest/"common.csv"):
        c=counts.pop((row["window"],int(row["lag"]),row["side"]))
        check(all(int(row[k])==v for k,v in c.items()),"summary")
    check(not counts,"summary missing")
    return dict(original=len(decisions),later=len(later),rows=len(observed),errors=0)


def run(dest):
    verify("PAIR_LOCK","PAIR_RESULTS","PAIR_CHECKS","CHRONOLOGY_LOCK","CHRONOLOGY_RESULTS",
           "CHRONOLOGY_CHECK","PAIR_MARKET")
    check(not dest.exists(),"new directory")
    dest.mkdir()
    detail=join()
    save(detail,dest/"anchors.csv.gz")
    save(summarize(detail),dest/"common.csv")
    result=audit(dest)
    dump(result,dest/"check.json")
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]))
