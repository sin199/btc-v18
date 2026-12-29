"""Fixed UTC month bootstrap and exact-clock paired diagnostics. No row resampling."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .base import MAIN,SPANS,save,dump,check
from .grade import ARMS,SIMPLE,months

N=20000
SEED=221229
REFERENCES=("level","B_on_X","best","B","allX","old","fade60","D_on_X","D","XR","XR_on_X","coin")


def ratios(blocks,n,d):
    cnt=blocks@d
    val=np.divide(blocks@n,cnt,out=np.full(len(cnt),np.nan),where=cnt>0)
    return val


def run(results,dest):
    table=pd.read_csv(results/"monthly.csv")
    ledger=pd.read_csv(results/"ledger.csv.gz",usecols=["window","method","lag","t","entry","end","first_side"])
    samples=[]
    rng=np.random.Generator(np.random.PCG64(SEED))
    for window in ("primary","recent"):
        names=months(window)
        m=len(names)
        ix=rng.integers(0,m,(N,m))
        weights=np.zeros((N+1,m),dtype=np.int64)
        weights[0]=1
        np.add.at(weights,(np.arange(N)[:,None]+1,ix),1)
        check((weights.sum(1)==m).all(),"incomplete month block")
        for lag in MAIN:
            p=table[(table.window==window)&(table.lag==lag)]
            def values(key):
                return p.pivot(index="month",columns="method",values=key).loc[names,list(ARMS)].to_numpy(float)
            den=values("n")
            for metric in ("right","first","lead","joint"):
                num=values(metric)
                rates={k:ratios(weights,num[:,j],den[:,j]) for j,k in enumerate(ARMS)}
                # Random direction earns only half the nonzero unambiguous outcomes.
                if metric=="joint":
                    q=ledger
                    q=q[(q.window==window)&(q.lag==lag)&(q.method=="X")]
                    perm=(np.sign(q.end-q.entry)*q.first_side==1)*.5
                    coin=perm.groupby(pd.to_datetime(q.t,unit="ms").dt.strftime("%Y-%m")).sum().reindex(names,fill_value=0)
                    random=coin.to_numpy()
                else:
                    key={"right":"coin_end","first":"coin_first","lead":"eligible"}[metric]
                    random=values(key)[:,0]*(.5 if metric=="lead" else 1.)
                rates["coin"]=ratios(weights,random,den[:,0])
                rates["best"]=np.maximum.reduce([rates[k] for k in (*SIMPLE,"coin")])
                rates["level"]=np.zeros(N+1)
                for tag in REFERENCES:
                    delta=rates["X"]-rates[tag]
                    usable=np.isfinite(delta[1:])
                    primary=(window=="primary" and metric in ("right","first") and tag=="B_on_X")
                    tail=.00625 if primary else .025
                    lo,hi=(np.quantile(delta[1:][usable],[tail,1-tail]) if usable.all() else [np.nan]*2)
                    samples.append(dict(window=window,lag=lag,metric=metric,reference=tag,
                        x_rate=rates["X"][0],other_rate=rates[tag][0],estimate=delta[0],
                        confidence=1-2*tail,low=lo,high=hi,usable=int(usable.sum()),primary=int(primary)))
    frame=pd.DataFrame(samples)
    dest.mkdir()
    save(frame,dest/"paired.csv")
    tests=frame[frame.primary==1]
    check(len(tests)==4,"four registered contrasts")
    baseline=frame[(frame.reference=="best")&(frame.window=="primary")&frame.metric.isin(["right","first"])]
    decision=dict(family=len(tests),paired_intervals=len(frame),draws=N,seed=SEED,
                  all_incremental_lower_positive=bool(tests.low.gt(0).all()),
                  all_control_lower_positive=bool(baseline.low.gt(0).all()),missed_draws=int((N-frame.usable).sum()))
    dump(decision,dest/"facts.json")
    print(decision)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
