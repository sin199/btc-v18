"""Paired blocks include months with zero alerts. No resampling across windows."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import MAIN,check,save,dump,verify
from .grade import months
from .timing import ARMS
from .compare import ratios

METRICS=["right","first","untied","conditional_first","lead","joint"]
TRIALS=20_000
SEED=221230


def run(folder):
    verify("TIMING_DESIGN","TIMING_LOCK")
    table=pd.read_csv(folder/"monthly.csv")
    rng=np.random.Generator(np.random.PCG64(SEED))
    comparisons=[]
    for w in ("primary","recent"):
        dates=months(w)
        n=len(dates)
        draws=rng.integers(n,size=(TRIALS,n))
        weights=np.zeros((TRIALS+1,n),dtype=np.int64)
        weights[0]=1
        np.add.at(weights,(1+np.arange(TRIALS)[:,None],draws),1)
        check((weights.sum(1)==n).all(),"block size")
        for lag in MAIN:
            p=table[(table.window==w)&(table.lag==lag)]
            def panel(field):
                return p.pivot(index="month",columns="method",values=field).loc[dates,ARMS].to_numpy(float)
            for key in METRICS:
                target=panel("first" if key=="conditional_first" else key)
                total=panel("untied" if key=="conditional_first" else "n")
                rates={k:ratios(weights,target[:,j],total[:,j]) for j,k in enumerate(ARMS)}
                rates["level"]=np.zeros(TRIALS+1)
                for k,reference in rates.items():
                    if k=="Z":
                        continue
                    effect=rates["Z"]-reference
                    primary=(w=="primary" and k in ("O","F") and key in ("right","first"))
                    tail=.003125 if primary else .025
                    valid=int(np.isfinite(effect[1:]).sum())
                    left,right=(np.quantile(effect[1:],[tail,1-tail]) if valid==TRIALS else (np.nan,np.nan))
                    comparisons.append(dict(window=w,lag=lag,metric=key,reference=k,estimate=effect[0],
                                            z_rate=rates["Z"][0],other_rate=reference[0],confidence=1-2*tail,
                                            low=left,high=right,usable=valid,primary=int(primary)))
    frame=pd.DataFrame(comparisons)
    family=frame[frame.primary==1]
    check(len(family)==8 and len(frame)==240,"test family")
    facts=dict(draws=TRIALS,seed=SEED,tests=len(frame),adjusted=len(family),
               positive_lower=int((family.low>0).sum()),invalid_draws=int((TRIALS-frame.usable).sum()))
    save(frame,folder/"paired.csv")
    dump(facts,folder/"contrasts.json")
    print(facts)


if __name__=="__main__":
    run(Path(sys.argv[1]))
