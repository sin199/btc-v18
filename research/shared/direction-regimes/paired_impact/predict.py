"""Fit and lock signs without reading quotes, outcome ledgers, coverage or costs."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit
from .base import cohort,panel,save,dump,check,DAY,M,CUT,RECENT,DATES
from .features import build,MODELS,FULL,SIMPLE

METHODS = ["O",*MODELS,"G",*SIMPLE]


def read(feed):
    with gzip.open(feed/"paired.npy.gz","rb") as stream:
        data = np.load(stream,allow_pickle=False)
    summary = json.loads((feed/"summary.json").read_text())
    check(sha256(data.tobytes()).hexdigest()==summary["array_sha"],"paired data")
    history = pd.read_csv(feed/"history.csv")
    past = pd.read_csv(feed/"past.csv")
    times = history.t.to_numpy()
    check(np.array_equal(times,cohort().t.unique()),"raw time index")
    check(np.array_equal(past.t,times[times+37*M<=RECENT-DAY]),"maturity boundary")
    return data,history,past


def fit(z,label):
    w = np.zeros(z.shape[1])
    diag = np.diag(np.r_[0.,np.full(len(w)-1,50.)])
    for _ in range(40):
        p = expit(z@w)
        g = z.T@(p-label)+diag@w
        if np.max(np.abs(g))<1.e-9:
            return w
        hessian = (z.T*(p*(1-p)))@z+diag
        w -= np.linalg.solve(hessian,g)
    raise RuntimeError("Newton iteration")


def pair(x,y,q):
    mean,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1.
    def transform(a):
        return np.c_[np.ones(len(a)),np.clip((a-mean)/sd,-4,4)]
    z,v = transform(x),transform(q)
    up = fit(z,y==2)
    down = fit(z,y==-2)
    params = dict(mean=mean.tolist(),sd=sd.tolist(),up=up.tolist(),down=down.tolist())
    ticks = np.rint(1e8*(expit(v@up)-expit(v@down))).astype(np.int64)
    return params,ticks


def train_one(start,stop,sample,history,mat,ok,ok50,baseline):
    # The caller must have already truncated training labels physically to the safe window.
    t = history.t.to_numpy()
    eligible = (t+37*M<=start-DAY)
    check(np.array_equal(sample.t.to_numpy(),t[eligible]),"label isolation")
    train = np.flatnonzero(eligible)
    train = train[sample.active.to_numpy() & ok[eligible] & ok50[eligible]]
    y = np.sign(sample.open33-sample.open3)+np.sign(sample.open36-sample.open6)
    y = y.to_numpy()[train]
    forward = np.flatnonzero((t>=start)&(t<stop))
    check(len(train)>0 and t[train[-1]]+37*M<=start-DAY<=t[forward[0]]-DAY,"purge")
    profile = dict(start=start,stop=stop,last_label_end=t[train[-1]]+37*M,first_test=t[forward[0]],
                   pool=len(sample),n=len(train),up=(y==2).sum(),down=(y==-2).sum(),new=len(forward))
    result = baseline.iloc[forward].copy()
    result["t"],result["start"] = t[forward],start
    result["valid80"],result["valid50"] = ok[forward],ok50[forward]
    models = {}
    for name,x in mat.items():
        good = (ok50 if name=="E" else ok)[forward]
        estimates,scores = pair(x[train],y,x[forward[good]])
        models[name] = estimates
        raw = np.zeros(len(forward),dtype=np.int64)
        raw[good] = scores
        result["score_"+name] = raw
        result[name] = np.sign(raw)
    return result,profile,models


def forecast(data,history,past,roster):
    tables,ok,ok50,baseline = build(data,history)
    audit = pd.DataFrame(dict(t=history.t,valid50=ok50,valid80=ok))
    for k,names in [("X",FULL),("J",FULL[7:]),("E",FULL)]:
        for field in names:
            audit[k+"_"+field] = tables[k][:,FULL.index(field)]
    scores,stats,fits = [],[],[]
    for start,stop in zip(DATES[:-1],DATES[1:],strict=True):
        sample = past.loc[past.t+37*M<=start-DAY].copy()
        result,profile,models = train_one(start,stop,sample,history,tables,ok,ok50,baseline)
        scores.append(result)
        stats.append(profile)
        fits.append(dict(start=start,params=models))
    v = pd.concat(scores,ignore_index=True)
    chosen = roster[roster.t>=CUT].merge(v,on="t",validate="many_to_one")
    chosen.insert(0,"window",panel(chosen.t.to_numpy()))
    agree = chosen.X.eq(chosen.D)&chosen.X.ne(0)&chosen.valid80
    chosen["G"] = np.where(agree,chosen.X,0)
    for name in MODELS:
        chosen[name] = np.where(chosen[name]==0,chosen.O,chosen[name])
    check(len(chosen)==len(roster[roster.t>=CUT]),"all clocks")
    check(not chosen.duplicated(["clock","t"]).any(),"repeated alert")
    check(chosen[["O",*MODELS]].isin([-1,1]).all().all(),"full side")
    return audit,pd.DataFrame(stats),dict(columns=MODELS,fits=fits),chosen


def run(feed,dest):
    audit,blocks,models,calls = forecast(*read(feed),cohort())
    rows = []
    for (window,clock),g in calls.groupby(["window","clock"]):
        for method in METHODS:
            d = g[method]
            rows.append(dict(window=window,clock=clock,method=method,opportunities=len(d),
                             n=d.ne(0).sum(),longs=d.eq(1).sum(),shorts=d.eq(-1).sum(),
                             unequal_O=(d!=g.O).sum(),unequal_fade15=(d!=g.fade15).sum(),
                             unequal_A=(d!=g.A).sum(),unequal_J=(d!=g.J).sum(),
                             incomplete80=(~g.valid80).sum(),incomplete50=(~g.valid50).sum()))
    dest.mkdir(parents=True,exist_ok=False)
    save(audit,dest/"features.csv.gz")
    save(calls,dest/"votes.csv.gz")
    save(blocks,dest/"training.csv")
    save(pd.DataFrame(rows),dest/"differences.csv")
    dump(models,dest/"models.json")
    print(blocks.to_string(index=False))
    print(calls.groupby(["window","clock"]).size().unstack())


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
