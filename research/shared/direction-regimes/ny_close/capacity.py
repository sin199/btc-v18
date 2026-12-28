"""Reject infeasible time calendars before a direction model exists. No trade selection."""
from pathlib import Path
import csv
import re
import sys

import numpy as np
import pandas as pd

from .audit_limits import maximum
from .design import ROOT, M, START, inputs, check, save, dump, verify, digest
from .envelope import possible
from .filter_file import scope, validate
from .history.calls import load_perp, START as ORIGIN
from .limits import targets

GOALS = ("end","touch","advance")


def potential(grid,times,origin):
    chunks = []
    for i in range(0,len(times),2048):
        t = times[i:i+2048]
        at = (t-origin)//M
        check((t%M==0).all() and at.min()>0 and at.max()+37<=len(grid),"minute coverage")
        prior = grid[at-1,3]
        matrix = grid[at[:,None]+np.arange(37)]
        cols = {}
        for k in (180,360):
            up,down = [possible(matrix,prior,np.full(len(t),side),k) for side in (1,-1)]
            for metric in GOALS:
                cols[k,metric] = up[metric]+2*down[metric]
        chunks.append(pd.DataFrame(cols,index=t))
    return pd.concat(chunks)


def classes(a,b):
    check(a.shape==b.shape and a.ndim==1 and a.size>0 and
          np.isin(a,[0,1,2,3]).all() and np.isin(b,[0,1,2,3]).all(),"direction sets")
    both = (a&b)>0
    split = (a!=0)&(b!=0)&~both
    counts = tuple(int(x.sum()) for x in (both,split,(a!=0)&(b==0),(a==0)&(b!=0),(a==0)&(b==0)))
    check(sum(counts)==len(a),"calendar partition")
    return counts


def summarise(key,months,pot,truth=None,quality=None):
    results = []
    n = 20*months
    q = (7*n+9)//10
    for goal in GOALS:
        a,b = [pot[k,goal].to_numpy() for k in (180,360)]
        nums = classes(a,b)
        cap = maximum(nums)
        row = dict(**key,target=goal,months=months,slots=len(a),required=n,
                   min_each=q,min_both=2*q-n,available_fast=int((a>0).sum()),
                   available_slow=int((b>0).sum()),same=nums[0],split=nums[1],
                   fast_only=nums[2],slow_only=nums[3],neither=nums[4],
                   minute_cap=cap,minute_per_month=cap/months,minute_reject=int(cap<n))
        if truth is not None:
            observed = [truth[k,goal].to_numpy() for k in (180,360)]
            local = quality.mismatches.to_numpy()>0
            flags = quality.flag.to_numpy()>0
            check(np.array_equal(truth.index,pot.index) and np.array_equal(quality.index,pot.index)
                  and (flags|~local).all(),"row alignment")
            misses = ((observed[0]&~a)!=0)|((observed[1]&~b)!=0)
            row["minute_breaches"] = int(misses.sum())
            row["outside_local"] = int((misses&~local).sum())
            row["flagged"] = int(flags.sum())
            row["flag_cap"] = maximum(classes(np.where(flags,3,a),np.where(flags,3,b)))
            row["raw_cap"] = maximum(classes(*observed))
            if not row["outside_local"]:
                check(row["raw_cap"]<=row["flag_cap"],"actual exceeds stressed bound")
            row["raw_per_month"] = row["raw_cap"]/months
            row["raw_reject"] = int(row["raw_cap"]<n)
        results.append(row)
    return results


def parse(file):
    values = []
    with file.open(newline="",encoding="utf-8-sig") as f:
        reader = csv.reader(f,strict=True)
        check(next(reader,None)==["method","t"],"Expected method,t")
        for r in reader:
            check(len(r)==2 and re.fullmatch("[1-9][0-9]{12}",r[1]),"UTC milliseconds")
            values.append((r[0],int(r[1]),1))
    return pd.DataFrame(values,columns=["method","t","d"])


def file(folder,roster,begin,end,dest):
    verify("CAPACITY_CODE","CAPACITY_DESIGN","FILTER_CODE")
    original = digest(roster)
    start,stop,count = scope(begin,end)
    df = validate(parse(roster),start,stop)
    p,_ = inputs(folder)
    out = []
    for method,g in df.groupby("method"):
        flags = potential(p,g.t.to_numpy(),START)
        out.extend(summarise(dict(method=method),count,flags))
    report = pd.DataFrame(out)
    check(digest(roster)==original,"roster changed")
    dest.mkdir()
    save(report,dest/"summary.csv")
    dump(dict(calendar_sha256=original,source_sha256=digest(folder/"source.json"),begin=begin,
              exclusive_end=end,delays_after_close=[120,300],mode="aggregate rejection only"),
         dest/"inputs.json")
    print(report.to_string(index=False))


def sample(path,grid,epoch):
    df = pd.read_csv(path/"locked/calls.csv",usecols=lambda c:c in ["t","clock","window"])
    if "window" not in df:
        df["window"] = "earlier"
    p = pd.read_csv(path/"market/quotes.csv.gz")
    labels = {}
    for k in (180,360):
        data = p[p.lag==k].set_index("t",verify_integrity=True).loc[df.t]
        for goal,events in targets(data).items():
            labels[k,goal] = ((events>0).astype(int)+2*(events<0).astype(int))
    raw = pd.DataFrame(labels,index=df.t)
    quality = pd.read_csv(path/"market/quality.csv").set_index("t",verify_integrity=True)
    ceilings = potential(grid,df.t.to_numpy(),epoch)
    result = []
    for (period,clock),rows in df.groupby(["window","clock"]):
        n = {"primary":30,"recent":6,"earlier":23}[period]
        key = dict(window=period,clock=clock)
        result.extend(summarise(key,n,ceilings.loc[rows.t],raw.loc[rows.t],quality.loc[rows.t]))
    return result


def test(current,earlier,dest):
    verify("CAPACITY_CODE","CAPACITY_DESIGN","FILTER_CODE","MARKET","HISTORY_MARKET")
    p,_ = inputs(current)
    results = sample(ROOT,p,START)+sample(ROOT/"history",load_perp(earlier),ORIGIN)
    out = pd.DataFrame(results)
    dest.mkdir()
    save(out,dest/"summary.csv")
    print(out[out.target=="advance"].to_string(index=False))


if __name__=="__main__":
    if sys.argv[1]=="file":
        src,roster,a,b,dest = sys.argv[2:]
        file(Path(src),Path(roster),a,b,Path(dest))
    elif sys.argv[1]=="test":
        test(*map(Path,sys.argv[2:]))
    else:
        raise SystemExit("use file or test")
