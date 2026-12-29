"""Check every paired interval from the scored rows using direct month indexing."""
import csv
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .base import HERE,check,verify,dump


def run(dest):
    verify("CONTRASTS","RESULTS")
    book=pd.read_csv(HERE/"results/ledger.csv.gz")
    tests=pd.read_csv(HERE/"comparison/paired.csv")
    book["month"]=pd.to_datetime(book.t,unit="ms",utc=True).dt.strftime("%Y-%m")
    rng=np.random.default_rng(221229)
    baseline="long short fade60 old fade15 trend15 repair coin".split()
    primary=0
    targets=0
    checks=0
    for w,first,count in [("primary","2023-12",30),("recent","2026-06",6)]:
        dates=pd.period_range(first,periods=count,freq="M").astype(str)
        sample=rng.choice(count,size=(20000,count))
        for lag in (180,360):
            p=book[(book.lag==lag)&(book.window==w)]
            a=p[p.method=="X"].copy()
            a["method"]="coin"
            a["right"]=.5*(a.entry!=a.end)
            a["first"]=.5*a.first_side.ne(0)
            a["joint"]=.5*((a.end-a.entry)*a.first_side>0)
            a["lead"]=.5*a.eligible
            panel=pd.concat([p,a])
            report=tests[(tests.window==w)&(tests.lag==lag)]
            for metric in ("right","first","lead","joint"):
                data={}
                for name,g in panel.groupby("method"):
                    months=g.groupby("month")[metric].agg(["sum","size"]).reindex(dates,fill_value=0)
                    totals=months.to_numpy()
                    series=totals[sample].sum(axis=1)
                    check(np.all(series[:,1]>0),"empty draw")
                    data[name]=np.r_[g[metric].mean(),series[:,0]/series[:,1]]
                data["best"]=np.stack([data[v] for v in baseline]).max(axis=0)
                data["level"]=np.zeros(20001)
                for row in report[report.metric==metric].itertuples():
                    r=data[row.reference]
                    effect=data["X"]-r
                    crit=w=="primary" and row.reference=="B_on_X" and metric in ("right","first")
                    tail=.00625 if crit else .025
                    ordered=np.sort(effect[1:])
                    def cut(portion):
                        n=(len(ordered)-1)*portion
                        a=int(n)
                        return ordered[a]+(n-a)*(ordered[a+1]-ordered[a])
                    expected=[data["X"][0],r[0],effect[0],cut(tail),cut(1-tail),1-2*tail]
                    actual=[row.x_rate,row.other_rate,row.estimate,row.low,row.high,row.confidence]
                    np.testing.assert_allclose(expected,actual,rtol=0,atol=1e-12)
                    check(row.primary==crit and row.usable==20000,"family")
                    primary+=int(crit)
                    targets+=int(crit and row.low>0)
                    checks+=1
    check(checks==len(tests)==192 and primary==4,"test count")
    dump(dict(intervals=checks,adjusted=primary,positive_adjusted=targets,
              resamples=20000,discrepancies=0),dest)
    print("independent paired intervals",checks)


if __name__=="__main__":
    run(Path(sys.argv[1]))
