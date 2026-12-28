"""As-of trigger, prior fitted coefficients, per-clock ranking. No test price or event inputs."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.source import START, DATES, SPANS
from onset_clock.features import matrix, simple, SIMPLE, COLUMNS, finish_sum, shock
from onset_clock.predict import walk, points
from ..base import M, DAY, OLD, CUT, RECENT, inputs, previous, check, save, panel

HERE = Path(__file__).resolve().parent
CLOCKS = ("K","L","R")


def lag_to(flag,now):
    k = np.arange(len(flag))
    last = np.maximum.accumulate(np.where(flag,k,-100))
    return now-last[now-1]


def derive(p,s):
    i = np.arange((DATES[0]-120*DAY-START)//M-6,len(p))
    ok = (finish_sum(p[:,4]<=0,i,61)==0)&(finish_sum(s[:,4]<=0,i-2,61)==0)
    high = pd.Series(p[:,1]).rolling(11).max().to_numpy()[i]
    low = pd.Series(p[:,2]).rolling(11).min().to_numpy()[i]
    q = high*500<=low*501
    a = shock(p[:,6],i)
    j = np.flatnonzero(ok&(np.arange(len(i))>=6))
    q_lag = lag_to(ok&q,j)
    a_lag = lag_to(ok&~q&a,j)
    same = q[j]&a[j]
    left = ~q[j]&a[j]&(q_lag<=5)
    right = q[j]&~q[j-1]&~a[j]&(a_lag<=5)
    check(((same.astype(int)+left+right)<=1).all(),"clock collision")
    select = same|left|right
    ix = i[j[select]]
    arm = np.select([same,left],["K","L"],default="R")[select]
    gap = np.select([left,right],[q_lag,a_lag],default=0)[select]
    return pd.DataFrame(dict(t=START+ix*M,i=ix,clock=arm,distance=gap))


def simulate(p,s):
    previous("locked/models.json","locked/training.csv","locked/states.csv.gz")
    fits = json.loads((OLD/"locked/models.json").read_text())
    check(fits["features"]==COLUMNS,"feature order")
    training = pd.read_csv(OLD/"locked/training.csv").set_index("block")
    table = derive(p,s)
    x = matrix(p,s,table.i.to_numpy())
    timer = dict.fromkeys(CLOCKS,0)
    blocks = []
    for start,stop,ref in zip(DATES[:-1],DATES[1:],fits["fits"],strict=True):
        tr = training.loc[start]
        check(start==ref["block"] and tr.lo==start-661*DAY and tr.cutoff==start-121*DAY
              and tr["last"]+37*M<=tr.cutoff and tr.cutoff+DAY==tr.rank_start,"historical fit")
        stop_time = SPANS["primary" if start<RECENT else "recent"][1]
        model = ref["full"]
        eligible = (table.t>=start-120*DAY)&(table.t<stop)&(table.t+37*M<=stop_time)
        for code in CLOCKS:
            rows = np.flatnonzero(eligible&(table.clock==code))
            t = table.t.to_numpy()[rows]
            score = points(x[rows],model)
            logged,timer[code] = walk(t,score,start,timer[code])
            state = pd.DataFrame(logged,columns=["id","prior","ge","reason"])
            pos = state.pop("id").to_numpy(int)
            ref_id = rows[pos]
            state[["t","distance"]] = table.loc[ref_id,["t","distance"]].to_numpy()
            state["block"] = start
            state["window"] = panel(state.t.to_numpy())
            state["clock"] = code
            state["score"] = score[pos]
            state["direction"] = np.sign(score[pos]).astype(int)
            state[SIMPLE] = simple(x[ref_id])
            z = (x[ref_id]-model["mean"])/model["sd"]
            state["outside"] = (np.abs(z)>4).sum(1)
            blocks.append(state)
    return pd.concat(blocks,ignore_index=True).sort_values("t",ignore_index=True)


def generate(folder,dest):
    p,s = inputs(folder)
    df = simulate(p,s)
    old = pd.read_csv(OLD/"locked/states.csv.gz")
    columns = ["prior","ge","reason","t","block","clock","score","direction",*SIMPLE]
    pd.testing.assert_frame_equal(old.loc[old.clock=="K",columns].reset_index(drop=True),
                                df.loc[df.clock=="K",columns].reset_index(drop=True),check_exact=True)
    chosen = df[(df.reason=="send")&(df.t>=CUT)].reset_index(drop=True)
    check(not chosen.t.duplicated().any() and chosen.direction.abs().eq(1).all(),"selection")
    check((chosen.groupby("clock").t.diff().dropna()>=60*M).all(),"cooldown")
    counts = []
    for (window,code),g in df.groupby(["window","clock"]):
        for kind,u in (("all",g),("send",g[g.reason=="send"])):
            counts.append(dict(window=window,clock=code,kind=kind,n=len(u),longs=(u.direction==1).sum(),
                          shorts=(u.direction==-1).sum(),opposed_fade15=(u.direction!=u.fade15).sum(),
                          clipped=(u.outside>0).sum(),**{"gap_"+str(i):int((u.distance==i).sum())
                                                        for i in range(6)}))
    dest.mkdir(parents=True,exist_ok=False)
    save(df,dest/"state.csv.gz")
    save(chosen,dest/"selected.csv")
    save(pd.DataFrame(counts),dest/"counts.csv")
    print(pd.DataFrame(counts).query("kind=='send'").to_string(index=False))


if __name__=="__main__":
    generate(*map(Path,sys.argv[1:]))
