"""Match each independent market wave to at most one delivered alarm for each locked policy."""
from bisect import bisect_left
from collections import Counter,defaultdict
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from ..coverage import waves
from ..independent import read,demand,output,same
from ..base import M,check,MAIN,SPLIT,save
from .measure import RULES,CLOCKS,PRIOR,votes,HOME

KEY = ["window","clock","lag","edge","method","group"]


def match(touch,t,d,lag,edge):
    # Forward search starting at the first admissible alarm.
    lo = touch+edge*1000-lag*1000-30*M
    start = np.searchsorted(t,lo)
    stop = np.searchsorted(t,lo+25*M,side="right")
    check(((stop-start)<=1).all(),"more than one reminder")
    valid = stop!=start
    matched = np.full(len(touch),-1,np.int64)
    side = np.zeros(len(touch),np.int64)
    matched[valid],side[valid] = t[start[valid]],d[start[valid]]
    check(len(np.unique(matched[valid]))==valid.sum(),"same alert in multiple waves")
    return matched,side


def run(dest):
    w = waves()
    _,selected = votes()
    rows,linked = [],[]
    for win in SPLIT:
        current = w[w.window==win].reset_index(drop=True)
        side = current.side.to_numpy()
        for c in CLOCKS:
            use = selected[(selected.window==win)&(selected.clock==c)]
            for lag in MAIN:
                for edge in [0,59]:
                    details = current[["window","touch","side"]].assign(clock=c,lag=lag,edge=edge)
                    for m in RULES:
                        u = use[use.method==m].sort_values("t")
                        t,d = match(current.touch.to_numpy(),u.t.to_numpy(),u.d.to_numpy(),lag,edge)
                        details[m+"_t"] = t
                        details[m] = d
                        for group,flag in [("all",side!=0),("up",side==1),("down",side==-1)]:
                            old = (details.MM.to_numpy()==side)&flag
                            yes = (d==side)&flag
                            bad = (d==-side)&flag
                            absent = (t<0)&flag
                            ambiguous = (d==0)&(t>=0)&flag
                            n = flag.sum()
                            check((yes|bad|absent|ambiguous).sum()==n,"wave partition")
                            rows.append(dict(window=win,clock=c,lag=lag,edge=edge,method=m,group=group,
                                             total=n,aligned=yes.sum(),opposite=bad.sum(),absent=absent.sum(),
                                             no_side=ambiguous.sum(),missed=n-yes.sum(),found=(yes&~old).sum(),
                                             lost=(old&~yes).sum(),retained=(yes&old).sum(),recall=yes.sum()/n))
                    linked.append(details[(details.MM_t>=0)|(details.FF_t>=0)])
    full = pd.DataFrame(rows)
    prior = pd.read_csv(PRIOR/"misses/events.csv")
    shared = ["window","clock","lag","edge","group","total","aligned","opposite","absent","missed"]
    pd.testing.assert_frame_equal(full[full.method=="MM"][shared].sort_values(shared,ignore_index=True),
                                  prior[shared].sort_values(shared,ignore_index=True),check_exact=True)
    dest.mkdir(parents=True,exist_ok=False)
    save(full,dest/"counts.csv")
    save(pd.concat(linked,ignore_index=True),dest/"matched.csv.gz")
    print(full[(full.method=="FF")&(full.edge==0)&(full.group=="all")].to_string(index=False))


def independent(dest,report):
    # Reverse lookup: from each alert, find the first wave at least five minutes later.
    event = defaultdict(list)
    for r in read(ROOT.parent/"premium/market/waves.csv.gz"):
        tick = int(r["touch"])
        if 1733011200000<=tick<1796083200000:
            group = "primary" if tick<1780272000000 else "recent"
            event[group].append((tick,int(r["side"])))
    demand(len(event["primary"])==7835 and len(event["recent"])==2479,"event counts")
    grid = {(r["window"],r["clock"],int(r["lag"]),int(r["edge"]),int(r["touch"])):r
            for r in read(dest/"matched.csv.gz")}
    totals = defaultdict(Counter)
    expected = {}
    for r in read(HOME/"locked/roster.csv"):
        w,c,t = r["window"],r["clock"],int(r["t"])
        for lag in (180,360):
            for edge in (0,59):
                start = t+lag*1000-edge*1000
                j = bisect_left(event[w],(start+300000,-2))
                if j==len(event[w]) or event[w][j][0]>start+1800000:
                    continue
                touch,side = event[w][j]
                key = w,c,lag,edge,touch
                u = expected.setdefault(key,dict(side=side))
                for a in "MF":
                    if r["take_"+a]!="True":
                        continue
                    for b in "MF":
                        m = a+b
                        demand(m not in u,"duplicate wave")
                        u[m],u[m+"_t"] = int(r[b]),t
    demand(set(grid)==set(expected),"matched event keys")
    for key,row in grid.items():
        u = expected[key]
        for m in ("MM","FF","MF","FM"):
            demand(int(row[m])==u.get(m,0) and int(row[m+"_t"])==u.get(m+"_t",-1)
                   and int(row["side"])==u["side"],(key,m))
            old = u.get("MM")==u["side"]
            new = u.get(m)==u["side"]
            for label in ["all","up" if u["side"]>0 else "down"]:
                cnt = totals[(*key[:-1],m,label)]
                cnt.update(present=int(m in u),aligned=int(new),opposite=int(u.get(m)==-u["side"]),
                           no_side=int(u.get(m)==0),found=int(new and not old),lost=int(old and not new),
                           retained=int(old and new))
    denom = {(win,group):sum(int(group=="all" or side==({"up":1,"down":-1}.get(group)))
                            for _,side in rows) for win,rows in event.items() for group in ("all","up","down")}
    tested = set()
    for row in read(dest/"counts.csv"):
        w,c,lag,edge,m,g = (row[x] for x in KEY)
        key = w,c,int(lag),int(edge),m,g
        demand(key not in tested,"duplicate count")
        tested.add(key)
        ref = totals[key]
        n = denom[w,g]
        ref.update(total=n,missed=n-ref["aligned"],absent=n-ref["present"],recall=ref["aligned"]/n)
        for k in row.keys()-set(KEY):
            same((key,k),row[k],ref[k])
    demand(len(tested)==2*3*2*2*4*3 and tested==totals.keys(),"missing counts")
    output(dict(matched_rows=len(expected),cells=len(tested),waves=sum(map(len,event.values())),
                audit_differences=0),report)


if __name__=="__main__":
    {"build":run,"check":independent}[sys.argv[1]](*map(Path,sys.argv[2:]))
