"""Two separate daily clocks. Only the later R calculation ever sees the extra five bars."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import sys
import numpy as np
import pandas as pd
from scipy.special import expit

from onset_clock.predict import estimate, design
from paired_impact.early.learn import first_goal
from .design import (ROOT, CLOCKS, START, END, DATES, M, DAY, FULL, HEAD, ARMS, check,
                     verify, inputs, fingerprint, dump, save)


def sessions():
    tz = ZoneInfo("America/New_York")
    day = date(2021,12,1)
    rows = []
    while day < date(2026,12,1):
        if day.weekday() < 5:
            for clock in CLOCKS:
                dt = datetime.combine(day,time.fromisoformat(clock),tzinfo=tz)
                t = int(dt.timestamp())*1000-M
                window = "train" if t < DATES[0] else ("recent" if t >= DATES[-2] else "primary")
                rows.append((day.isoformat(),clock,int(dt.utcoffset().total_seconds()/3600),
                             t,(t-START)//M,window))
        day += timedelta(days=1)
    df = pd.DataFrame(rows,columns=["day","clock","offset","t","i","window"])
    check(df.t.diff().dropna().ge(60*M).all() and df.t.iloc[-1]+37*M<END, "schedule")
    return df


def visible(p,s,i):
    # i is inclusive for perp. Both series start at i-49. Spot stops at i-2.
    check(i >= 49 and len(p)>i and len(s)>i-2, "not yet visible")
    a, b = p[i-49:i+1], s[i-49:i-1]
    if not (a[:,4].min()>0 and b[:,4].min()>0):
        return None
    def ret(x):
        return (int(x[-1,3])-int(x[0,0]))*10000/int(x[0,0])
    def flow(x):
        return (2*int(x[:,5].sum())-int(x[:,4].sum()))/int(x[:,4].sum())
    hi,lo = int(a[:,1].max()),int(a[:,2].min())
    values = [ret(a),ret(a[-10:]),(hi-lo)*10000/int(a[0,0]),
              (int(a[-1,3])-lo)/(hi-lo) if hi>lo else 0.5,
              ret(a[:48])-ret(b),flow(a),flow(a[-10:]),flow(b),flow(b[-8:])]
    signs = [int(np.sign(a[-1,3]-a[-k,0])) for k in (15,50)]
    return values+signs


def features(p,s,frame):
    out = []
    for i in frame.i:
        x = visible(p[:i+1],s[:i-1],i)
        out.append(x if x is not None else [np.nan]*(len(FULL)+2))
    return pd.DataFrame(out, columns=FULL+["s15","s50"], index=frame.index)


def train(prefix,rows,cutoff):
    check(START+len(prefix)*M == cutoff, "training slice")
    past = rows.loc[rows.t+37*M<=cutoff].dropna(subset=FULL)
    k = past.i.to_numpy()
    complete = (prefix[k[:,None]+np.arange(37),4]>0).all(axis=1)
    used = past.loc[complete]
    ix = used.i.to_numpy()
    f,g = [first_goal(prefix,ix,lag) for lag in (3,6)]
    target = np.where(f==g,f,0)
    check(set(target)=={-1,0,1} and len(used)>100, "training diversity")
    fits = {name:estimate(used[cols].to_numpy(),target==1,target==-1)
            for name,cols in (("P",HEAD),("W",FULL))}
    row = dict(cutoff=cutoff,n=len(ix),last_end=int(used.t.max()+37*M),
               up=int(sum(target==1)),down=int(sum(target==-1)),neither=int(sum(target==0)),
               labels_sha256=fingerprint(np.column_stack([used.t.to_numpy(),f,g])))
    return row,fits


def predict(x,fit):
    good = x.notna().all(axis=1).to_numpy()
    scores = np.zeros(len(x),np.int64)
    a = design(x.loc[good].to_numpy(),np.array(fit["mean"]),np.array(fit["sd"]))
    scores[good] = np.rint(1e8*(expit(a@fit["up"])-expit(a@fit["down"]))).astype(np.int64)
    return scores


def lock(table,theta):
    eligible = table[FULL].notna().all(axis=1)
    s = table.s15.fillna(0).astype(int)
    z = table[["day","clock","offset","t","window"]].copy()
    z["available"] = eligible.astype(int)
    for name,cols in (("P",HEAD),("W",FULL)):
        z[name+"_score"] = predict(table[cols],theta[name])
        z[name] = np.sign(z[name+"_score"])
    z["trend15"],z["fade15"],z["fade50"] = s,-s,-table.s50.fillna(0).astype(int)
    z["long"],z["short"] = z.available,-z.available
    check(z[list(ARMS)].isin([0,-1,1]).all().all(), "direction")
    return z


def forecast(p,s):
    calendar = sessions()
    base = calendar.join(features(p,s,calendar))
    samples, weights, calls = [],[],[]
    for clock in CLOCKS:
        prior = base[base.clock==clock]
        for start,stop in zip(DATES[:-1],DATES[1:],strict=True):
            cutoff = start-DAY
            row,theta = train(p[:(cutoff-START)//M],prior,cutoff)
            check(row["last_end"]+DAY<=start, "isolation")
            samples.append(dict(clock=clock,start=start,**row))
            weights.append(dict(clock=clock,start=start,**theta))
            block = prior[(prior.t>=start)&(prior.t<stop)]
            calls.append(lock(block,theta).assign(block=start))
    now = pd.concat(calls).sort_values("t",ignore_index=True)
    check(now.t.equals(calendar.loc[calendar.window!="train","t"].reset_index(drop=True)),
          "calendar slot omitted")
    return base,pd.DataFrame(samples),weights,now


def refresh(p,s,now,weights):
    # These records are deliberately not part of the 15:50 table.
    q = now[["day","clock","t","block"]].copy()
    q["i"] = (q.t-START)//M+5
    values = features(p,s,q)
    q["R_score"] = 0
    q["available"] = values.notna().all(axis=1).astype(int)
    for theta in weights:
        with_fit = (q.clock==theta["clock"]) & (q.block==theta["start"])
        q.loc[with_fit,"R_score"] = predict(values.loc[with_fit,FULL],theta["W"])
    q["R"] = np.sign(q.R_score)
    q["asof_ms"] = q.t+6*M+1000
    return q.drop(columns="i").join(values[FULL])


def run(source,dest):
    verify("CODE")
    p,s = inputs(source)
    base,logs,weights,now = forecast(p,s)
    later = refresh(p,s,now,weights)
    dest.mkdir(exist_ok=False)
    save(base,dest/"visible.csv.gz")
    save(logs,dest/"training.csv")
    dump(weights,dest/"weights.json")
    save(now,dest/"calls.csv")
    save(later,dest/"refresh.csv.gz")
    counts = now.groupby(["window","clock"]).agg(slots=("t","size"),usable=("available","sum"),
                 up=("W",lambda x:sum(x>0)),down=("W",lambda x:sum(x<0)))
    save(counts.reset_index(),dest/"slots.csv")
    print(counts.to_string())


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
