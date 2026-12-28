"""Missed independent market waves. Timing and side are distinct dimensions."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock.audit_wave import denominator, PRIMARY, RECENT
from ..base import check, save, inputs, previous, M, MAIN, OLD, ROOT as STUDIES, digest, PINS
from ..independent import read, verify_files, output, demand, same
from ..selector.waves import match
from .learn import ROOT, PHASE, SIMPLE

FLOW = "premium/market/waves.csv.gz"
METHODS = {"S":("S","S"),"O":("O","O"),"F":("F","F"),
           "SO":("S","O"),"OS":("O","S"),**{col:("S",col) for col in SIMPLE}}


def alerts():
    verify_files(ROOT,"LOCK")
    raw = pd.read_csv(ROOT/"locked/roster.csv.gz")
    pieces = []
    for name,(timing,sign) in METHODS.items():
        choose = raw.loc[raw["take_"+timing]]
        pieces.append(choose[["t","window"]].assign(method=name,d=choose[sign].to_numpy()))
    issued = pd.concat(pieces,ignore_index=True)
    check(not issued.duplicated(["t","method"]).any() and issued.d.isin([0,1,-1]).all()
          and (issued.groupby("method").t.diff().dropna()>=60*M).all(),"alert chronology")
    return issued


def episodes():
    check(digest(STUDIES/FLOW)==PINS[FLOW],"wave source")
    frame = pd.read_csv(STUDIES/FLOW)
    frame = frame[frame.window.isin(PHASE)].copy()
    for w,(start,stop) in PHASE.items():
        g = frame[frame.window==w]
        check((g.touch>=start).all() and (g.touch<stop).all() and
              (g.touch.diff().dropna()>=60*M).all() and g.side.abs().eq(1).all(),"episode keys")
    return frame


def run(dest):
    issued = alerts()
    events = episodes()
    history = pd.read_csv(ROOT/"locked/candidates.csv.gz")
    detail,total = [],[]
    for w in PHASE:
        e = events[events.window==w].reset_index(drop=True)
        truth = e.side.to_numpy()
        g = history[history.window==w]
        start = g.t.to_numpy()
        selected = {k:v for k,v in issued[issued.window==w].groupby("method")}
        for lag in MAIN:
            for edge in [0,59]:
                prior = e.touch.to_numpy()+edge*1000-lag*1000
                a,b = start.searchsorted(prior-30*M),start.searchsorted(prior-5*M,side="right")
                candidates = b-a
                tick = dict(window=w,lag=lag,edge=edge)
                view = e[["side","touch"]].assign(**tick,candidates=candidates)
                for name,sub in selected.items():
                    when,d = match(e.touch.to_numpy(),sub.t.to_numpy(),sub.d.to_numpy(),lag,edge)
                    view[name+"_t"],view[name] = when,d
                for name,(base,_) in METHODS.items():
                    block = np.r_[0,np.cumsum((g["reason_"+base]=="cooldown").to_numpy())]
                    cooldown = block[b]-block[a]
                    side = view[name].to_numpy()
                    absent = view[name+"_t"].to_numpy()<0
                    none = absent&(candidates==0)
                    suppressed = absent&(cooldown>0)
                    filtered = absent&~none&~suppressed
                    view[base+"_blocked"] = cooldown
                    check((none|suppressed|filtered).sum()==absent.sum(),"timing loss")
                    for tag,use in [("all",truth!=0),("up",truth>0),("down",truth<0)]:
                        n = int(use.sum())
                        yes = use&(truth==side)
                        old = use&(truth==view.O.to_numpy())
                        wrong = use&(truth==-side)
                        skipped = use&absent
                        zero = use&~absent&(side==0)
                        check(n==yes.sum()+wrong.sum()+skipped.sum()+zero.sum(),"partition")
                        count = dict(total=n,aligned=yes.sum(),opposite=wrong.sum(),absent=skipped.sum(),
                               no_direction=zero.sum(),missed=n-yes.sum(),recovered=(yes&~old).sum(),
                               lost=(old&~yes).sum(),retained=(yes&old).sum(),no_candidate=(none&use).sum(),
                               cooldown=(suppressed&use).sum(),below_filter=(filtered&use).sum(),
                               recall=yes.sum()/n)
                        total.append(dict(**tick,method=name,group=tag,**count))
                detail.append(view)
    full = pd.DataFrame(total)
    previous("results/coverage.csv")
    ref = pd.read_csv(OLD/"results/coverage.csv")
    ref = ref[(ref.method=="K")&ref.lag.isin(MAIN)].rename(
        columns={"waves":"total","correct":"aligned","miss":"absent","suppressed":"cooldown"})
    columns = [k for k in ref if k in full and k!="method"]
    key = ["window","lag","edge","group"]
    pd.testing.assert_frame_equal(full[full.method=="O"][columns].sort_values(key,ignore_index=True),
            ref[columns].sort_values(key,ignore_index=True),check_dtype=False,atol=1e-10,rtol=1e-12)
    dest.mkdir(exist_ok=False,parents=True)
    save(full,dest/"counts.csv")
    save(pd.concat(detail,ignore_index=True),dest/"traces.csv.gz")
    focus = full.query("window=='primary' and group=='all' and method in ['S','O','F']")
    print(focus[["lag","edge","method","total","aligned","opposite","absent",
                 "recovered","lost","no_candidate","cooldown","below_filter"]].to_string(index=False))


def verify(dest,report):
    """Go forward from each candidate to its next potential event, without an interval join."""
    verify_files(ROOT,"LOCK")
    events = defaultdict(list)
    for r in read(STUDIES/FLOW):
        if r["window"] in ("primary","recent"):
            events[r["window"]].append((int(r["touch"]),int(r["side"])))
    clocks = {w:[t for t,_ in a] for w,a in events.items()}
    links = defaultdict(list)
    records = list(read(ROOT/"locked/candidates.csv.gz"))
    for r in records:
        t,w = int(r["t"]),r["window"]
        for lag in [180,360]:
            for edge in [0,59]:
                start = t+(lag-edge)*1000
                i = bisect_left(clocks[w],start+300000)
                j = bisect_right(clocks[w],start+1800000)
                demand(0<=j-i<=1,t)
                if j>i:
                    links[w,lag,edge,clocks[w][i]].append(r)
    counts = defaultdict(Counter)
    seen = set()
    for x in read(dest/"traces.csv.gz"):
        w,lag,edge,t = x["window"],int(x["lag"]),int(x["edge"]),int(x["touch"])
        key = w,lag,edge,t
        demand(key not in seen and edge in (0,59) and lag in (180,360),key)
        seen.add(key)
        ix = bisect_left(clocks[w],t)
        d = int(x["side"])
        demand(events[w][ix]==(t,d),t)
        r = links.pop(key,[])
        demand(int(x["candidates"])==len(r),t)
        for name,(timing,sign) in METHODS.items():
            issued = [m for m in r if m["reason_"+timing]=="send"]
            blocked = sum(m["reason_"+timing]=="cooldown" for m in r)
            demand(len(issued)<=1 and int(x[timing+"_blocked"])==blocked,key)
            at,s = (int(issued[0]["t"]), int(issued[0][sign])) if issued else (-1,0)
            demand(at==int(x[name+"_t"]) and s==int(x[name]),(key,name))
            old = int(x["O"])==d
            for tag in ["all","up" if d>0 else "down"]:
                counts[w,lag,edge,name,tag].update(total=1,aligned=int(s==d),opposite=int(s==-d),
                    absent=int(at==-1),no_direction=int(at>=0 and s==0),missed=int(s!=d),
                    recovered=int(s==d and not old),lost=int(s!=d and old),retained=int(s==d and old),
                    no_candidate=int(not r),cooldown=int(not issued and blocked>0),
                    below_filter=int(not issued and blocked==0 and len(r)>0))
    n = len(counts)
    for row in read(dest/"counts.csv"):
        key = row["window"],int(row["lag"]),int(row["edge"]),row["method"],row["group"]
        item = counts.pop(key)
        for col,val in item.items():
            same((key,col),row[col],val)
        same(key,row["recall"],item["aligned"]/item["total"])
    demand(not links and not counts and len(seen)==sum(map(len,events.values()))*4,"coverage")
    output(dict(waves={k:len(a) for k,a in events.items()},groups=n,rows=len(seen),errors=0),report)


def raw(minutes,report):
    p,_ = inputs(minutes)
    table = episodes()
    total = {}
    for w,period in [("primary",PRIMARY),("recent",RECENT)]:
        check_frame = denominator(p,period)
        pd.testing.assert_frame_equal(check_frame,table[table.window==w][check_frame.columns].reset_index(drop=True),
                                      check_exact=True)
        total[w] = len(check_frame)
    output(dict(independent_waves=total,errors=0),report)


if __name__=="__main__":
    {"run":run,"audit":verify,"raw":raw}[sys.argv[1]](*map(Path,sys.argv[2:]))
