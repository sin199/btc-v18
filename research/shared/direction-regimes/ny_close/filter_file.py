"""Offline preliminary rejection for frozen BTCUSDT forecasts. No execution or price downloads."""
from pathlib import Path
import argparse
import csv
import re

import numpy as np
import pandas as pd

from .design import M, START, END, inputs, save, dump, check, digest, verify
from .envelope import possible, aggregate


def scope(begin,end):
    check(all(re.fullmatch(r"20[0-9]{2}-(?:0[1-9]|1[0-2])",k) for k in (begin,end)),
          "Expected two YYYY-MM boundaries")
    low,high = [int(pd.Timestamp(t+"-01",tz="UTC").value//1000000) for t in (begin,end)]
    check(START<=low<high<=END,"Outside verified minute archive")
    return low,high,len(pd.date_range(begin+"-01",end+"-01",freq="MS",inclusive="left"))


def validate(table,low,high):
    check(list(table.columns)==["method","t","d"] and len(table)>0,"Expected columns method,t,d")
    check(table.method.map(lambda v:bool(re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,47}",str(v)))).all(),
          "Use short public method codes beginning with a letter")
    check(not table.duplicated(["method","t"]).any(),"Repeated method and time")
    check(table.d.isin([-1,0,1]).all(),"Directions must be -1, 0 or 1")
    check(pd.api.types.is_integer_dtype(table.t) and pd.api.types.is_integer_dtype(table.d),
          "Use integers for times and direction")
    check(((table.t%M==0)&(table.t>=low)&(table.t<high)&(table.t>=START+M)
           &(table.t<=END-37*M)).all(),"Bad UTC minute, review bounds or incomplete archived path")
    check(all(g.t.is_monotonic_increasing for _,g in table.groupby("method")),"Unordered time")
    return table[table.d!=0].copy()


def parse(path):
    with path.open(newline="",encoding="utf-8-sig") as f:
        reader = csv.reader(f,strict=True)
        check(next(reader,None)==["method","t","d"],"CSV header")
        rows = []
        for row in reader:
            check(len(row)==3 and re.fullmatch("[1-9][0-9]{12}",row[1])
                  and row[2] in ("1","0","-1"),"Expected UTC milliseconds and integer direction")
            rows.append((row[0],int(row[1]),int(row[2])))
    return pd.DataFrame(rows,columns=["method","t","d"])


def simulate(p,rows,lags=(180,360)):
    chunks = []
    for j in range(0,len(rows),2000):
        sample = rows.iloc[j:j+2000]
        start = (sample.t.to_numpy()-START)//M
        prev = p[start-1,3]
        block = p[start[:,None]+np.arange(37)]
        for lag in lags:
            flags = possible(block,prev,sample.d,lag)
            chunks.append(sample.assign(lag=lag,**flags))
    return pd.concat(chunks,ignore_index=True)


def screens(p,table,begin,end,lags=(180,360)):
    lo,hi,months = scope(begin,end)
    sent = validate(table,lo,hi)
    check(len(sent) and set(sent.method)==set(table.method),"Every method needs a sent alert")
    labels = simulate(p,sent,lags).assign(clock="registered",window=begin+"_"+end)
    stats = aggregate(labels)
    reports = []
    for name,g in table.groupby("method"):
        ref = stats[(stats.method==name)&(stats.group=="all")&stats.lag.isin([180,360])]
        total = int((g.d!=0).sum())
        info = dict(method=name,months=months,calendar_rows=len(g),sent=total,silent=len(g)-total,
                    long=int((g.d==1).sum()),short=int((g.d==-1).sum()),monthly_mean=total/months)
        for metric in ["range_end","end","touch","advance"]:
            z = ref[ref.metric==metric]
            check(len(z)==2 and set(z.lag)=={180,360},"Missing primary delays")
            cap = int(z.max_keep.min())
            info[metric+"_kept_upper"] = cap
            info[metric+"_monthly_upper"] = cap/months
            info[metric+"_ruled_out"] = int(cap<20*months)
        reports.append(info)
    return labels,stats,pd.DataFrame(reports)


def run(source,roster,begin,end,dest):
    verify("CODE","FILTER_DESIGN","FILTER_CODE","TRANSFER_CODE")
    p,_ = inputs(source)
    original = digest(roster)
    data = parse(roster)
    _,stats,overview = screens(p,data,begin,end)
    check(digest(roster)==original,"CSV changed during read")
    dest.mkdir(exist_ok=False)
    save(stats,dest/"breakdown.csv")
    save(overview,dest/"check.csv")
    dump(dict(roster_sha256=original,begin=begin,exclusive_end=end,asset="Binance BTCUSDT UM",
              label="optimistic ceiling only",aligned_seconds=[180,360],monthly_minimum=20,
              minimum_accuracy="7/10",public_source_sha256=digest(source/"source.json")),
         dest/"inputs.json")
    print(overview.to_string(index=False))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path,help="verified onset_clock.source output")
    parser.add_argument("roster",type=Path,help="chronological CSV with method,t,d")
    parser.add_argument("begin",help="first UTC month, YYYY-MM")
    parser.add_argument("end",help="exclusive upper UTC month, YYYY-MM")
    parser.add_argument("dest",type=Path,help="new directory")
    run(**vars(parser.parse_args()))
