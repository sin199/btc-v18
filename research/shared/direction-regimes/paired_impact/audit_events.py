"""Independent forward search from each alert and candidate, never backfilling a wave."""
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
import sys
import numpy as np
from .independent import HOME,OLD,DIRECT,demand,read,same,output,verify_files
from .audit_grades import NAMES

B = HOME/"stagger"
MISS = B/"misses"
MONTHS = {"primary":(1733011200000,1780272000000),"recent":(1780272000000,1796083200000)}


def by(file,keys):
    d = {}
    for r in read(file):
        k = tuple(r[z] for z in keys)
        demand(k not in d,k)
        d[k] = r
    return d


def lookup(when,t,lag):
    # First event at least 5 minutes after the alert. Spacing precludes a second choice.
    a = t+lag*1000
    i = bisect_left(when,a+300000)
    if i<len(when) and when[i]<=a+1800000:
        return i
    return -1


def allocations(when,clock,lag,votes,states):
    n = len(when)
    arrivals = np.full(n,-1,np.int64)
    reasons = np.zeros(n,np.int8)
    for start,why in states:
        k = lookup(when,start,lag)
        if k>=0:
            reasons[k] = max(reasons[k],why)
    for t in votes:
        k = lookup(when,t,lag)
        if k!=-1:
            demand(arrivals[k]<0,"wave double assignment")
            arrivals[k] = t
    if clock!="H":
        demand(np.array_equal(arrivals>=0,reasons==3),"candidate-to-send")
    else:
        reasons[arrivals>=0] = 3
    return arrivals,reasons


def grouped(sides):
    yield "all",np.ones(len(sides),bool)
    yield "up",sides==1
    yield "down",sides==-1


def measure(rows,idx,values):
    record = rows.pop(idx)
    for name,x in values.items():
        same((idx,name),record[name],x)


def audit(dest=None):
    for key in ("RESULTS","LOCK","STAGGER","STAGGER_EVENTS","ATTRIBUTION"):
        verify_files(HOME,key)
    events = list(read(HOME.parent/"premium/market/waves.csv.gz"))
    v = defaultdict(dict)
    s = defaultdict(list)
    for src,folder in [("a",OLD),("b",B)]:
        path = "states.csv.gz" if src=="a" else "state.csv.gz"
        for r in read(folder/"locked"/path):
            t = int(r["t"])
            if t<MONTHS["primary"][0]:
                continue
            tag = "recent" if t>=MONTHS["recent"][0] else "primary"
            s[src,tag,r["clock"]].append((t,{"rank":1,"cooldown":2,"send":3}[r["reason"]]))
    for src,file in [("a",HOME/"locked/votes.csv.gz"),("b",B/"locked/selected.csv")]:
        for r in read(file):
            v[src,r["window"],r["clock"]][int(r["t"])] = r
    rows = by(DIRECT/"waves.csv",["window","lag","edge","clock","method","group"])
    other = by(MISS/"events.csv",["window","lag","edge","clock","group"])
    stages = by(MISS/"stages.csv",["window","lag","edge","K_stage","clock"])
    matches = by(DIRECT/"matches.csv.gz",["window","lag","edge","clock","touch"])
    times = by(MISS/"received.csv.gz",["window","lag","edge","touch"])
    sources = by(HOME/"breakdown/lead_windows.csv.gz",["window","lag","edge","touch"])
    summary = dict(regular_groups=len(rows),regular_matches=len(matches),
                   stagger_groups=len(other),stagger_matches=len(times),stage_groups=len(stages))
    for tag,(lo,hi) in MONTHS.items():
        w = [r for r in events if lo<=int(r["touch"])<hi]
        side = np.array([int(r["side"]) for r in w])
        for lag in (180,360):
            for edge in (0,59):
                when = [int(r["touch"])+edge*1000 for r in w]
                demand(min(np.diff(when))>=3600000,"wave separation")
                prefix = (tag,str(lag),str(edge))
                for arm in "KCVH":
                    key = ("a",tag,arm)
                    t,cause = allocations(when,arm,lag,v[key],s[key])
                    n = len(t)
                    pos = np.flatnonzero(t>=0)
                    signs = np.zeros((len(NAMES),n),np.int8)
                    for j in pos:
                        row = matches.pop(prefix+(arm,w[j]["touch"]))
                        demand(int(row["t"])==t[j] and row["cause"]=="issued","match")
                        for k,m in enumerate(NAMES):
                            signs[k,j] = int(v[key][t[j]][m])
                            demand(int(row[m])==signs[k,j],m)
                    prior = signs[0]==side
                    for label,sel in grouped(side):
                        z = np.bincount(cause[sel],minlength=4)
                        for name,d in zip(NAMES,signs,strict=True):
                            gain = (d==side)&sel
                            neutral = (d==0)&sel
                            gap = (neutral&(t>=0)).sum()
                            measure(rows,prefix+(arm,name,label),dict(total=sel.sum(),
                                aligned=gain.sum(),opposite=((d==-side)&sel).sum(),absent=neutral.sum(),
                                missed=sel.sum()-gain.sum(),available=z[3],recall=gain.sum()/sel.sum(),
                                new=(gain&~prior).sum(),lost=(prior&~gain&sel).sum(),
                                gate_skip=gap if name=="G" else 0,no_direction=gap if name!="G" else 0,
                                no_candidate=z[0] if arm!="H" else 0,rank=z[1],cooldown=z[2],
                                no_original=z[0] if arm=="H" else 0))
                stage = np.array([sources.pop(prefix+(r["touch"],))["stage"] for r in w])
                mapped = {}
                any_seen = np.zeros(len(w),bool)
                for arm in "KLR":
                    key = ("b",tag,arm)
                    t,cause = allocations(when,arm,lag,v[key],s[key])
                    d = np.array([int(v[key][a]["direction"]) if a>=0 else 0 for a in t])
                    good = d==side
                    any_seen |= d!=0
                    mapped[arm] = (d,t,cause)
                    if arm=="K":
                        baseline = good
                        seen = d!=0
                    for label,sel in grouped(side):
                        z = np.bincount(cause[sel],minlength=4)
                        measure(other,prefix+(arm,label),dict(total=sel.sum(),aligned=good[sel].sum(),
                            opposite=((d==-side)&sel).sum(),absent=(d[sel]==0).sum(),
                            missed=(~good[sel]).sum(),retained=(sel&baseline&good).sum(),
                            found=(sel&~baseline&good).sum(),lost=(sel&baseline&~good).sum(),
                            overlap=((d!=0)&seen&sel).sum(),rank=z[1],cooldown=z[2],none=z[0],
                            recall=good[sel].mean(),K_aligned=baseline[sel].sum()))
                    for src in np.unique(stage):
                        sel = stage==src
                        measure(stages,prefix+(src,arm),dict(total=sel.sum(),paired=(d[sel]!=0).sum(),
                            aligned=good[sel].sum(),opposite=(d[sel]==-side[sel]).sum(),
                            available=(cause[sel]>0).sum()))
                for j in np.flatnonzero(any_seen):
                    r = times.pop(prefix+(w[j]["touch"],))
                    demand(r["K_stage"]==stage[j] and int(r["side"])==side[j],"matched stage")
                    for tag_clock,(d,t,c) in mapped.items():
                        demand((d[j],t[j],["none","rank","cooldown","sent"][c[j]])==
                               (int(r[tag_clock]),int(r[tag_clock+"_time"]),r[tag_clock+"_cause"]),
                               ("timing",tag_clock))
    demand(not any((rows,other,stages,matches,times,sources)),"unconsumed wave")
    output(dict(summary,mismatches=0),dest)


if __name__=="__main__":
    audit(*sys.argv[1:])
