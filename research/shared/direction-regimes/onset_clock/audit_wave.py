"""Reconstruct the independent event denominator from the pinned minutes, then sweep alerts forward."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PRIMARY = ("2023-12-01","2026-06-01")
RECENT = ("2026-06-01","2026-12-01")
MIN = 60000
FIRST = 1638316800000
ARMS = ("K","C","V","H","U","long","short","last","fade1","move15","fade15","flow5","counter5")


def check(x,info):
    if not x:
        raise ValueError(info)


def stamp(key):
    return int(datetime.fromisoformat(key).replace(tzinfo=timezone.utc).timestamp())*1000


def denominator(book,dates):
    lo,high = [(stamp(day)-FIRST)//MIN for day in dates]
    index = np.arange(lo,high-30,5)
    op = book[index,0]
    close = book[index+30,0]
    dist = (op+499)//500
    direction = (close>=op+dist)*1-(close<=op-dist)*1
    active = np.ones(len(index),bool)
    crossed = np.zeros(len(index),int)
    onset = np.full(len(index),-1)
    for n in range(31):
        bar = book[index+n]
        active &= bar[:,4]>0
        if n==30:
            break
        up,down = bar[:,1]>=op+dist,bar[:,2]<=op-dist
        touch = (onset<0)&(up|down)
        crossed[touch] = up[touch]*1-down[touch]*1
        onset[touch] = n
    usable = active & (direction==crossed) & (crossed!=0) & (onset>=5)
    picks = index[usable]
    sign = direction[usable]
    first = picks+onset[usable]
    # Input is sorted by anchor, so stable ordering preserves earliest anchor at a tied touch.
    i = first.argsort(kind="stable")
    j = 0
    out = []
    sorted_touch = first[i]
    while j<len(i):
        k = i[j]
        out.append((FIRST+MIN*picks[k],sign[k],FIRST+MIN*first[k]))
        j = int(sorted_touch.searchsorted(first[k]+60))
    return pd.DataFrame(out,columns=["anchor","side","touch"])


def place(row,when,lag):
    # Enumerate first subsequent wave for each alert. Two possible waves in the
    # same lead interval are excluded by the one-hour separation of the reference events.
    t = row.t.to_numpy()+lag*1000
    i = np.searchsorted(when,t+5*MIN)
    k = np.where(i<len(when))[0]
    k = k[when[i[k]]<=t[k]+30*MIN]
    return k,i[k]


def hit(row,when,lag):
    k,j = place(row[row.direction!=0],when,lag)
    check(np.unique(j).size==len(j),"multiple dispatches")
    answer = np.zeros(len(when),int)
    answer[j] = row[row.direction!=0].direction.to_numpy()[k]
    return answer


def trace(row,when,lag,truth):
    index,j = place(row,when,lag)
    reject = row.reason.to_numpy()[index]=="cooldown"
    good = row.direction.to_numpy()[index]==truth[j]
    size = np.bincount(j,minlength=len(when))
    denied = np.bincount(j[reject],minlength=len(when))
    aligned = np.bincount(j[reject & good],minlength=len(when))
    return size,denied,aligned


def rows(w,events,issued,raw):
    candidates = {m:a for m,a in raw[raw.window==w].groupby("clock")}
    calls = {m:a for m,a in issued[issued.window==w].groupby("clock")}
    kk = candidates["K"][candidates["K"].reason=="send"]
    for name in ARMS[4:]:
        calls[name] = kk[["t",name]].rename(columns={name:"direction"})
    truth = events.side.to_numpy()
    checks = []
    diffs = []
    ledgers = []
    for lag in (180,210,270,360,390):
        for edge in (0,59):
            touch = events.touch.to_numpy()+1000*edge
            answers = {m:hit(g,touch,lag) for m,g in calls.items()}
            info = dict(window=w,lag=lag,edge=edge)
            book = events[["touch","side"]].copy().assign(**info)
            for m in ARMS:
                out = answers[m]
                if m in candidates:
                    n,denied,same = trace(candidates[m],touch,lag,truth)
                    book[m+"_candidates"],book[m+"_blocked"] = n,denied
                if m in ARMS[:4]:
                    book[m] = out
                for group,d in [("all",0),("up",1),("down",-1)]:
                    eligible = np.abs(truth)==1 if d==0 else truth==d
                    product = truth*out
                    good = np.count_nonzero(eligible & (product==1))
                    opposite = np.count_nonzero(eligible & (product==-1))
                    absent = eligible & (out==0)
                    total = int(eligible.sum())
                    res = dict(**info,method=m,group=group,waves=total,correct=good,opposite=opposite,
                               miss=int(absent.sum()),recall=good/total)
                    if m in candidates:
                        below = absent & (n!=0)&(denied==0)
                        res.update(no_candidate=int(np.count_nonzero(absent & (n==0))),
                                   suppressed=int(np.count_nonzero(absent & (denied>0))),
                                   below_filter=int(below.sum()),
                                   suppressed_same=int(np.count_nonzero(absent & (same>0))))
                        prior = answers["H"]==truth
                        both = int(np.count_nonzero(eligible & (product==1) & prior))
                        old = int(np.count_nonzero(eligible & prior))
                        diffs.append(dict(**info,method=m,group=group,retained=both,gained=good-both,
                                          lost=old-both,neither=total-old-good+both))
                    checks.append(res)
            if lag in (180,360):
                ledgers.append(book)
    return pd.DataFrame(checks),pd.DataFrame(diffs),pd.concat(ledgers,ignore_index=True)


def run(book_file,results,dest):
    expected = json.loads((HERE/"months.json").read_text())
    check(sha256(book_file.read_bytes()).hexdigest()==expected["hashes"]["perp.npy"], "perp")
    book = np.load(book_file,mmap_mode="r",allow_pickle=False)
    raw = pd.read_csv(HERE/"locked/states.csv.gz")
    issued = pd.read_csv(HERE/"locked/selected.csv")
    known = pd.read_csv(HERE.parent/"premium/market/waves.csv.gz")
    summary = {}
    groups = []
    for w,dates in [("primary",PRIMARY),("recent",RECENT)]:
        ref = denominator(book,dates)
        fixed = known.loc[known.window==w,["anchor","side","touch"]].reset_index(drop=True)
        pd.testing.assert_frame_equal(fixed,ref,check_exact=True)
        summary[w] = dict(n=len(ref),up=int(ref.side.eq(1).sum()),down=int(ref.side.eq(-1).sum()))
        groups.append(rows(w,ref,issued,raw))
    for i,name in enumerate(["coverage.csv","wave_changes.csv","wave_ledger.csv.gz"]):
        data = pd.concat([g[i] for g in groups],ignore_index=True)
        official = pd.read_csv(results/name)
        keys = ["window","lag","edge"]+(["method","group"] if i<2 else ["touch"])
        a = data.set_index(keys).sort_index().sort_index(axis=1)
        b = official.set_index(keys).sort_index().sort_index(axis=1)
        pd.testing.assert_frame_equal(a,b,check_dtype=False,atol=1e-12,rtol=0)
        summary[name] = len(a)
    with dest.open("x") as f:
        json.dump(summary,f,sort_keys=True,indent=2)
        f.write("\n")
    print(summary)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
