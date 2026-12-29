"""Coverage over independent whole-market waves. Do not count every adjacent window as an event."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .base import HERE,MAIN,M,SPANS,check,save,verify,digest,WAVES,dump
from .grade import policies


def run(dest):
    verify("LOCK")
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","wave list")
    population=pd.read_csv(WAVES)
    pool=pd.read_csv(HERE/"locked/calls.csv")
    offers=policies()
    counts=[]
    links=[]
    for w in SPANS:
        events=population[population.window==w].sort_values("touch").reset_index(drop=True)
        slots=pool[pool.window==w]
        t=slots.t.to_numpy()
        check(np.min(np.diff(t))>=60*M and np.min(np.diff(events.touch))>=60*M,"isolated waves")
        truth=events.side.to_numpy()
        for lag in MAIN:
            for edge in (0,59):
                receipt=t+lag*1000
                touch=events.touch.to_numpy()+edge*1000
                pos=receipt.searchsorted(touch-5*M,side="right")-1
                exists=(pos>=0)&(receipt[pos]>=touch-30*M)
                keys=dict(window=w,lag=lag,edge=edge)
                z=events.loc[exists,["anchor","touch","side"]].assign(lag=lag,window=w,edge=edge,
                                                                      t=t[pos[exists]])
                z["X_reason"]=slots.X_reason.to_numpy()[pos[exists]]
                for tag,arms in offers.items():
                    signal=arms[arms.window==w].set_index("t").d.reindex(t,fill_value=0).to_numpy()
                    answer=np.where(exists,signal[pos],0)
                    z[tag]=answer[exists]
                    for group,d in (("all",0),("up",1),("down",-1)):
                        chosen=truth==d if d else np.ones(len(events),bool)
                        n=int(chosen.sum())
                        right=int(((answer==truth)&chosen).sum())
                        wrong=int(((answer==-truth)&chosen).sum())
                        inside=int((exists&chosen).sum())
                        silent=int((exists&chosen&(answer==0)).sum())
                        check(inside==right+wrong+silent,"wave partition")
                        counts.append(dict(**keys,method=tag,group=group,total=n,possible=inside,aligned=right,
                                           opposite=wrong,silent=silent,outside=n-inside,missed=n-right,
                                           recall=right/n))
                links.append(z)
    dest.mkdir()
    summary=pd.DataFrame(counts)
    matched=pd.concat(links,ignore_index=True)
    save(summary,dest/"coverage.csv")
    save(matched,dest/"links.csv.gz")
    print(len(summary),"partitions",len(matched),"matches across clocks")


if __name__=="__main__":
    run(Path(sys.argv[1]))
