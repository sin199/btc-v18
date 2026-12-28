"""Charge the same directional calls at every integer receipt second, without re-ranking."""
import gzip
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock.tape import items as old_items
from ..base import HERE, OLD, START, M, inputs, previous, check, dump, save
from ..delivery import C, COST, OFF, WATCH, read_marks, windows, observe, measure
from ..independent import verify_files
from ..selector.archives import items as selector_items
from ..selector.sweep import pool as old_marks
from .archive import items, route
from .learn import ROOT, SEL, ARMS

FIELDS = [*WATCH,"lead","right_after_opposite"]


def extract(source, cache, minutes, dest):
    readers = {"old":old_items,"selector":selector_items,"additional":items}
    verify_files(ROOT,"ROUTES")
    p,_ = inputs(minutes)
    trace = route()
    use = trace.loc[trace.source==source]
    t = use.t.to_numpy()
    prior = p[(t-START)//M-1,3]
    raw = windows(cache,t,readers[source]())
    grid = np.zeros((len(t),len(OFF),len(C)),np.int64)
    for j in range(0,len(t),24):
        grid[j:j+24] = observe(raw[j:j+24],prior[j:j+24])
    if source!="additional":
        verify_files(SEL,"SWEEP")
        historical,known = old_marks(SEL/"marks")
        common = historical[historical.t.isin(t)]
        loc = np.searchsorted(t,common.t.to_numpy())
        check(np.array_equal(known[common.index],grid[loc]),"received price changed")
        print(source,"overlapping prior time records",len(common))
    meta = dict(columns=C,schedule_sha256=sha256(t.tobytes()).hexdigest(),
                sha256=sha256(grid.tobytes()).hexdigest(),shape=list(grid.shape),
                missing=int(((grid[:,:,0]==0)|(grid[:,:,2]==0)).sum()))
    dest.mkdir(parents=True,exist_ok=False)
    with gzip.GzipFile(filename=str(dest/"marks.npy.gz"),mode="xb",mtime=0,compresslevel=6) as stream:
        np.save(stream,grid,allow_pickle=False)
    dump(meta,dest/"info.json")
    print(meta)


def combine(folder, market):
    trace = route()
    master = np.empty((len(trace),len(OFF),len(C)),dtype=np.int64)
    for name,group in trace.groupby("source"):
        master[group.index] = read_marks(folder/name,group)
    f = pd.read_csv(ROOT/"locked/roster.csv.gz")
    check(f.t.equals(trace.t),"same chronological order")
    q = pd.read_csv(market/"quotes.csv.gz").set_index(["t","lag"])
    for k in [180,210,270,360]:
        check(np.array_equal(q.xs(k,level="lag").loc[f.t,C].to_numpy(),master[:,k-180]),
              ("different fixed marks",k))
    return f,master


def curves(info, signs, value):
    key = info.copy()
    key.update(t=signs.t.to_numpy(),d=signs[info["method"]].to_numpy())
    for k in FIELDS:
        key[k+"_n"] = value[k].sum(1)
        key[k+"_both"] = value[k][:,0]&value[k][:,-1]
    individual = pd.DataFrame(key)
    grid,report = [],[]
    for tag,ok in (("all",key["d"]!=0),("long",key["d"]==1),("short",key["d"]==-1)):
        totals = {}
        for k,v in value.items():
            totals[k] = np.nanmean(v[ok],axis=0) if k in COST else v[ok].sum(0)
        group = dict(**info,group=tag,n=int(ok.sum()))
        grid.append(pd.DataFrame(dict(**group,lag=OFF,wait=OFF-60,**totals)))
        for k in FIELDS:
            full = key[k+"_n"][ok]
            both = key[k+"_both"][ok]
            report.append(dict(**group,metric=k,endpoints=both.sum(),
                stable=(full==181).sum(),never=(full==0).sum(),unstable=(both&(full<181)).sum(),
                minimum=totals[k].min(),maximum=totals[k].max()))
    return grid,report,individual


def run(marks,market,report,out):
    previous("settlements.csv")
    book,all_q = combine(marks,market)
    grid,summary,records = [],[],[]
    for code in ARMS:
        for w,g in book[book["take_"+code]].groupby("window"):
            q = all_q[g.index]
            z = measure(q,g[code].to_numpy())
            z["lead"] = z["first"] & (q[:,:,4]==-1) & (q[:,:,5]>=300) & (q[:,:,5]<1800)
            z["right_after_opposite"] = z["right"] & z["first_wrong"]
            check(np.array_equal(z["lead"] & z["right"],z["early"]),"lead projection")
            cells,tot,each = curves(dict(window=w,method=code),g,z)
            grid.extend(cells)
            summary.extend(tot)
            records.append(each)
    curve = pd.concat(grid,ignore_index=True)
    fixed = pd.read_csv(report/"summary.csv")
    r = fixed[(fixed["mode"]=="first")&(fixed.lag<=360)&fixed.method.isin(list(ARMS))]
    u = curve[curve.lag.isin([180,210,270,360])].rename(columns={"first":"first_correct",
           "first_wrong":"first_opposite","first_fast":"fast"})
    common = [k for k in r if k in u]
    keys = ["window","method","lag","group"]
    pd.testing.assert_frame_equal(r[common].sort_values(keys,ignore_index=True),
        u[common].sort_values(keys,ignore_index=True),check_dtype=False,rtol=1e-11,atol=1e-10)
    out.mkdir(exist_ok=False,parents=True)
    save(curve,out/"curve.csv.gz")
    save(pd.concat(records,ignore_index=True),out/"individual.csv.gz")
    stats = pd.DataFrame(summary)
    save(stats,out/"stable.csv")
    print(stats[(stats.group=="all")&(stats.method=="S")].to_string(index=False))


if __name__=="__main__":
    if sys.argv[1]=="extract":
        extract(sys.argv[2],*map(Path,sys.argv[3:]))
    elif sys.argv[1]=="score":
        run(*map(Path,sys.argv[2:]))
    else:
        raise ValueError("select extract or score")
