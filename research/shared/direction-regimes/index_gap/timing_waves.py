"""Count every wave from the same independent denominator. Keep misses outside the calendar."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,WAVES,M,SPANS,MAIN,check,digest,save,verify
from .timing import ARMS


def lookup(t,receipt_lag,touch):
    delivery=t+receipt_lag*1000
    i=np.searchsorted(delivery,touch-30*M,side="left")
    inside=(i<len(t))&(delivery[np.minimum(i,len(t)-1)]<=touch-5*M)
    return i,inside


def run(folder):
    verify("TIMING_LOCK","CONTRASTS","CHECKS")
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","wave hash")
    waves=pd.read_csv(WAVES)
    calls=pd.read_csv(HERE/"timing-lock.csv")
    summary=[]
    pairs=[]
    for w in SPANS:
        clock=calls[calls.window==w]
        t=clock.t.to_numpy()
        events=waves[waves.window==w].sort_values("touch")
        check(np.diff(t).min()>=60*M and np.diff(events.touch).min()>=60*M,"separation")
        truth=events.side.to_numpy()
        for lag in MAIN:
            for edge in (0,59):
                index,ok=lookup(t,lag,events.touch.to_numpy()+edge*1000)
                pair=events.loc[ok,["window","touch","side"]].assign(lag=lag,edge=edge,t=t[index[ok]])
                pair["Z_reason"]=clock.Z_reason.to_numpy()[index[ok]]
                for name in ARMS:
                    d=np.zeros(len(events),dtype=int)
                    d[ok]=clock[name+"_sent"].to_numpy()[index[ok]]
                    pair[name]=d[ok]
                    for group,direction in (("all",0),("up",1),("down",-1)):
                        mask=truth==direction if direction else truth!=0
                        n=mask.sum()
                        possible=(mask&ok).sum()
                        aligned=(mask&(truth==d)).sum()
                        wrong=(mask&(truth==-d)).sum()
                        silent=(mask&ok&(d==0)).sum()
                        check(aligned+wrong+silent==possible,"unaccounted misses")
                        summary.append(dict(window=w,lag=lag,edge=edge,method=name,group=group,
                                            total=n,possible=possible,aligned=aligned,opposite=wrong,
                                            silent=silent,outside=n-possible,missed=n-aligned,recall=aligned/n))
                pairs.append(pair)
    save(pd.DataFrame(summary),folder/"coverage.csv")
    save(pd.concat(pairs,ignore_index=True),folder/"links.csv.gz")
    print(len(summary),"wave partitions")


if __name__=="__main__":
    run(Path(sys.argv[1]))
