"""Run actual truncated production code on both a valid and, when present, fallback call per clock block."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from .predict import read,build,train_one
from .base import DATES,HERE,M,DAY,save,check


def run(out):
    x,history,labels = read(HERE/"feed")
    locked = pd.read_csv(HERE/"locked/votes.csv.gz")
    tests = []
    for start,stop in zip(DATES[:-1],DATES[1:],strict=True):
        block = locked[locked.start==start]
        for name,rows in block.groupby("clock"):
            for valid,g in rows.groupby("valid80"):
                r = g.iloc[len(g)//2]
                end = int(r.t)
                j = history.t.searchsorted(end,side="right")
                hist = history.iloc[:j].copy()
                train = labels[labels.t+37*M<=start-DAY].copy()
                # Nearby other clocks can refer to seconds beyond this cut.
                stamps = hist.t.to_numpy()[:,None]+np.arange(80)*1000
                for duration,models in [(50,"E"),(80,"PAXJD")]:
                    v = x[:j].copy()
                    v[stamps>=end+duration*1000] = -1
                    m,ok,early,base = build(v,hist)
                    a,_,_ = train_one(start,end+M,train,hist,m,ok,early,base)
                    current = a.iloc[-1]
                    check(current.t==end,"wrong cut")
                    for method in models:
                        check(r["score_"+method]==current["score_"+method],"as-of "+method)
                    tests.append(dict(start=start,clock=name,t=end,duration=duration,valid=valid,
                                      seconds_removed=(stamps>=end+duration*1000).sum(),
                                      last_label=train.t.max()+37*M,scores_compared=len(models)))
    data = pd.DataFrame(tests)
    save(data,out)
    print(len(data),"truncations",data.scores_compared.sum(),"scores")


if __name__=="__main__":
    run(Path(sys.argv[1]))
