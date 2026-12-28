"""Evaluate the locked clocks against the same external waves and show exactly what was gained/lost."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from ..base import check,HERE,MAIN,M,save,SPLIT
from ..coverage import waves
from ..audit_model import verify
from .lock import HERE as LOCAL,CLOCKS


def arrange(touch,lag,states):
    lo = touch-30*M-lag*1000
    hi = touch-5*M-lag*1000
    def count(times):
        return np.searchsorted(times,hi,side="right")-np.searchsorted(times,lo)
    issued = states[states.reason=="send"]
    t = issued.t.to_numpy()
    ok = count(t)
    check((ok<=1).all(),"duplicate dispatch")
    ids = np.searchsorted(t,lo)[ok>0]
    d = np.zeros(len(touch),int)
    when = np.full(len(touch),-1,dtype=np.int64)
    d[ok>0] = issued.direction.to_numpy()[ids]
    when[ok>0] = t[ids]
    check(len(np.unique(t[ids]))==len(ids),"an alert attached to several waves")
    denied = count(states.loc[states.reason=="cooldown","t"])
    n = count(states.t)
    cause = np.select([ok>0,denied>0,n>0],["sent","cooldown","rank"],default="none")
    return d,when,cause


def detail(name,lag,edge,w,f,b):
    g = w[w.window==name].copy().reset_index(drop=True)
    source = b[(b.window==name)&(b.lag==lag)&(b.edge==edge)]
    check(np.array_equal(g.touch,source.touch),"wave identity")
    g["lag"],g["edge"] = lag,edge
    g["K_stage"] = source.stage.to_numpy()
    for clock in CLOCKS:
        d,t,why = arrange(g.touch.to_numpy()+edge*1000,lag,f[(f.window==name)&(f.clock==clock)])
        g[clock],g[clock+"_time"],g[clock+"_cause"] = d,t,why
        if clock=="K":
            check(np.array_equal(t,source.t.to_numpy()),"different K match")
    return g


def tallies(df):
    rows = []
    for tag,g in [("all",df),("up",df[df.side>0]),("down",df[df.side<0])]:
        ref = g.K==g.side
        for clock in CLOCKS:
            d = g[clock]
            truth = d==g.side
            opposite = d==-g.side
            r = g[clock+"_cause"]
            base = dict(window=df.window.iloc[0],lag=df.lag.iloc[0],edge=df.edge.iloc[0],group=tag,
                        clock=clock,total=len(g),aligned=truth.sum(),opposite=opposite.sum(),
                        absent=d.eq(0).sum(),missed=(~truth).sum(),retained=(truth&ref).sum(),
                        found=(truth&~ref).sum(),lost=(ref&~truth).sum(),overlap=(g.K.ne(0)&d.ne(0)).sum(),
                        rank=(r=="rank").sum(),cooldown=(r=="cooldown").sum(),none=(r=="none").sum(),
                        recall=truth.mean(),K_aligned=ref.sum())
            check(base["absent"]==base["none"]+base["rank"]+base["cooldown"],"non-rank reason")
            rows.append(base)
    return rows


def run(out):
    verify("STAGGER","RESULTS","ATTRIBUTION")
    w = waves()
    f = pd.read_csv(LOCAL/"locked/state.csv.gz")
    check(f.reason.isin(["send","rank","cooldown"]).all(),"new denial")
    b = pd.read_csv(HERE/"breakdown/lead_windows.csv.gz")
    union,rows = [],[]
    for name in SPLIT:
        for lag in MAIN:
            for edge in (0,59):
                match = detail(name,lag,edge,w,f,b)
                union.append(match)
                rows.extend(tallies(match))
    full = pd.concat(union,ignore_index=True)
    summary = pd.DataFrame(rows)
    stages = []
    for clock in CLOCKS:
        tmp = full.assign(total=1,paired=full[clock]!=0,aligned=full[clock]==full.side,
                          opposite=full[clock]==-full.side,available=full[clock+"_cause"]!="none")
        stage = tmp.groupby(["window","lag","edge","K_stage"])[
            ["total","paired","aligned","opposite","available"]].sum().reset_index()
        stages.append(stage.assign(clock=clock))
    attr = pd.concat(stages,ignore_index=True)
    test = attr[(attr.K_stage=="disjoint")&attr.clock.ne("K")]
    sequence = pd.read_csv(LOCAL/"sequence.csv").set_index(["window","lag","edge"])
    for row in test.itertuples():
        z = sequence.loc[(row.window,row.lag,row.edge)]
        check(row.available==z[row.clock+"_any"] and row.paired==z[row.clock+"_sent"],"different stage")
    out.mkdir(parents=True,exist_ok=False)
    save(summary,out/"events.csv")
    save(attr,out/"stages.csv")
    save(full[full[list(CLOCKS)].ne(0).any(axis=1)],out/"received.csv.gz")
    print(summary[(summary.group=="all")&(summary.edge==0)].to_string(index=False))


if __name__=="__main__":
    run(Path(sys.argv[1]))
