"""Build the price-only decision roster. No outcome prices or funding are inputs."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.source import START,DATES,DAY,M
from onset_clock.predict import walk
from ..audit_model import verify
from ..base import CUT,RECENT,END,check,inputs,save
from ..stagger.lock import HERE as PRIOR,CLOCKS,derive

HOME = Path(__file__).resolve().parent


def extract(folder,target):
    p,s = inputs(folder)
    x = derive(p,s)
    i = x.i.to_numpy()
    x["then"] = p[i-15,3]
    x["now"] = p[i,3]
    check((x.t==i*M+START).all() and x.t.is_monotonic_increasing and x.t.is_unique,"clock")
    check((x[["then","now"]]>0).all().all(),"bad close")
    save(x.drop(columns="i"),target)


def signed(then,now):
    # Integer half-to-even, both inputs in cents.
    numerator = 100_000_000*(int(then)-int(now))
    whole,rem = divmod(numerator,int(then))
    return whole + int(rem*2>then or (rem*2==then and whole%2==1))


def price_run(df):
    score = np.array([signed(a,b) for a,b in zip(df.then,df.now,strict=True)],dtype=np.int64)
    pieces = []
    timers = dict.fromkeys(CLOCKS,0)
    for lo,hi in zip(DATES[:-1],DATES[1:],strict=True):
        end = END if lo>=RECENT else RECENT
        eligible = (df.t>=lo-120*DAY)&(df.t<hi)&(df.t+37*M<=end)
        for c in CLOCKS:
            subset = np.flatnonzero(eligible&(df.clock==c))
            t = df.t.to_numpy()[subset]
            logged,timers[c] = walk(t,score[subset],lo,timers[c])
            out = pd.DataFrame(logged,columns=["ix","prior_F","ge_F","reason_F"])
            ids = subset[out.pop("ix").to_numpy(int)]
            out["t"],out["clock"],out["block"] = df.t.to_numpy()[ids],c,lo
            out["score_F"] = score[ids]
            out["F"] = np.sign(out.score_F).astype(int)
            pieces.append(out)
    return pd.concat(pieces,ignore_index=True).sort_values("t",ignore_index=True)


def run(source,dest):
    verify("STAGGER")
    df = pd.read_csv(source)
    trial = price_run(df)
    old = pd.read_csv(PRIOR/"locked/state.csv.gz")
    keys = ["t","clock","block"]
    check(old[keys].equals(trial[keys]) and (old.fade15==trial.F).all(),"same opportunities")
    old = old[keys+["window","direction","reason"]].rename(columns={"direction":"M","reason":"reason_M"})
    u = old.merge(trial,on=keys,validate="1:1")
    u = u[u.t>=CUT].copy()
    u["take_M"] = u.reason_M.eq("send")
    u["take_F"] = u.reason_F.eq("send")
    u = u[u.take_M|u.take_F].reset_index(drop=True)
    ref = pd.read_csv(PRIOR/"locked/selected.csv")
    check(u.loc[u.take_M,"t"].tolist()==ref.t.tolist() and u.t.is_unique,"model schedule")
    for name in ("M","F"):
        chosen = u[u["take_"+name]]
        check(chosen[name].abs().eq(1).all() and
              (chosen.groupby("clock").t.diff().dropna()>=60*M).all(),"direction or cooldown")
    u["kind"] = np.select([~u.take_M,~u.take_F],["only_F","only_M"],default="both")
    counts = u.assign(diff=u.M.ne(u.F)).groupby(["window","clock","kind"]).agg(
        n=("t","size"),different=("diff","sum"),M_long=("M",lambda g:(g==1).sum()),
        F_long=("F",lambda g:(g==1).sum())).reset_index()
    dest.mkdir(exist_ok=False,parents=True)
    save(trial,dest/"ranks.csv.gz")
    save(u,dest/"roster.csv")
    save(counts,dest/"overlap.csv")
    print(len(trial),"opportunities",len(u),"union",sum(~u.take_M),"new")
    print(counts.to_string(index=False))


if __name__=="__main__":
    {"extract":extract,"run":run}[sys.argv[1]](*map(Path,sys.argv[2:]))
