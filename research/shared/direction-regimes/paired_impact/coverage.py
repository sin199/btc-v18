"""Match independently defined market waves to receipts, including timing and denial reasons."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .base import (check, previous, ROOT, OLD, digest, PINS, CUT, END, MAIN,
                   COHORTS, M, SPLIT, panel, save, dump, inputs)
from .grade import calls, METHODS

REL = "premium/market/waves.csv.gz"


def waves():
    check(digest(ROOT/REL)==PINS[REL],"event series pin")
    w = pd.read_csv(ROOT/REL)
    w = w[(w.touch>=CUT)&(w.touch<END)].sort_values("touch").reset_index(drop=True)
    check((w.window==panel(w.touch)).all() and w.side.isin([-1,1]).all(),"wave range")
    check((w.groupby("window").touch.diff().dropna()>=60*M).all(),"wave cooldown")
    return w


def rebuild(folder,dest):
    # Selection begins at the original 30-month start. Slice only after the cooldown.
    from onset_clock.audit_wave import denominator, PRIMARY, RECENT
    book,_ = inputs(folder)
    expected = waves()
    proof = {}
    for name,span in [("primary",PRIMARY),("recent",RECENT)]:
        z = denominator(book,span)
        fields = ["anchor","side","touch"]
        ref = expected[expected.window==name][fields].reset_index(drop=True)
        pd.testing.assert_frame_equal(z[z.touch>=CUT].reset_index(drop=True),ref)
        proof[name] = dict(original=len(z),retained=len(ref),up=int((ref.side==1).sum()),
                           down=int((ref.side==-1).sum()),mismatches=0)
    dump(proof,dest)
    print(proof)


def bounds(t,lo,hi):
    return np.searchsorted(t,lo),np.searchsorted(t,hi,side="right")


def match(ref,f,states,clock,lag,edge):
    touch = ref.touch.to_numpy()+1000*edge
    lo = touch-1000*lag-30*M
    hi = touch-1000*lag-5*M
    stamps = f.index.to_numpy()
    i,j = bounds(stamps,lo,hi)
    check(np.all(j-i<=1),"multiple candidates sent")
    ok = j>i
    n = len(ref)
    indicator = np.zeros((n,len(METHODS)),int)
    indicator[ok] = f.loc[:,METHODS].to_numpy()[i[ok]]
    u = np.full(n,-1,dtype=np.int64)
    u[ok] = stamps[i[ok]]
    g = ref.copy().assign(clock=clock,lag=lag,edge=edge,t=u)
    g["cause"] = np.where(ok,"issued","no_original")
    if clock!="H":
        a,b = bounds(states.t.to_numpy(),lo,hi)
        denied = (states.reason=="cooldown").to_numpy()
        prefix = np.r_[0,np.cumsum(denied)]
        sent = np.r_[0,np.cumsum((states.reason=="send").to_numpy())]
        check(np.array_equal(sent[b]-sent[a],ok.astype(int)),"dispatch disagreement")
        g["cause"] = np.select([ok,prefix[b]>prefix[a],b>a],
                               ["issued","cooldown","rank"],default="no_candidate")
    return pd.concat([g.reset_index(drop=True),pd.DataFrame(indicator,columns=METHODS)],axis=1)


def aggregate(g):
    rows = []
    for group,r in [("all",g),("up",g[g.side==1]),("down",g[g.side==-1])]:
        orig = r.O.to_numpy()
        side = r.side.to_numpy()
        present = orig!=0
        before = orig==side
        causes = r.cause.value_counts()
        for k in METHODS:
            d = r[k].to_numpy()
            good,bad,absent = d==side,d==-side,d==0
            abstained = present&absent
            row = dict(window=g.window.iloc[0],clock=g.clock.iloc[0],lag=g.lag.iloc[0],
                edge=g.edge.iloc[0],group=group,method=k,total=len(r),aligned=good.sum(),
                opposite=bad.sum(),absent=absent.sum(),missed=(~good).sum(),
                recall=good.mean(),available=present.sum(),new=(good&~before).sum(),
                lost=(before&~good).sum(),gate_skip=abstained.sum() if k=="G" else 0,
                no_direction=abstained.sum() if k!="G" else 0)
            for c in ("no_candidate","rank","cooldown","no_original"):
                row[c] = causes.get(c,0)
            check(row["absent"]==sum(row[c] for c in
                  ("no_candidate","rank","cooldown","no_original","gate_skip","no_direction")),
                  "unclassified missing wave")
            check(row["total"]==row["aligned"]+row["opposite"]+row["absent"],"partition")
            rows.append(row)
    return rows


def run(out):
    previous("locked/states.csv.gz")
    selected = calls()
    truth = waves()
    states = pd.read_csv(OLD/"locked/states.csv.gz",usecols=["clock","t","reason"])
    frames,rows = [],[]
    for name,(lo,hi) in SPLIT.items():
        w = truth[truth.window==name]
        for clock in COHORTS:
            f = selected[(selected.window==name)&(selected.clock==clock)]
            fixed = f.pivot(index="t",columns="method",values="d").sort_index()
            candidates = states[(states.clock==clock)&(states.t>=lo)&(states.t<hi)].sort_values("t")
            for lag in MAIN:
                for edge in (0,59):
                    hits = match(w,fixed,candidates,clock,lag,edge)
                    frames.append(hits[hits.t>=0])
                    rows.extend(aggregate(hits))
    out.mkdir(exist_ok=False,parents=True)
    save(pd.concat(frames,ignore_index=True),out/"matches.csv.gz")
    result = pd.DataFrame(rows)
    save(result,out/"waves.csv")
    print(result[(result.clock=="K")&(result.method=="X")&(result.group=="all")&
                 (result.edge==0)].to_string(index=False))


if __name__=="__main__":
    {"run":run,"rebuild":rebuild}[sys.argv[1]](*map(Path,sys.argv[2:]))
