"""Audit first-print availability and direction with official minute K-lines, without repricing signals."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from onset_clock.source import load
from .base import HERE,OLD,M,MAIN,START,check,previous,digest,verify,save
from .rank_pack import ORIGIN,pull
from .rank_grade import filters,SIDES

STAGES=("raw","passed","matched","controls","merged","Z")
FIELDS="right candle_right entry_price end_price changed availability removed added missing flat narrow broad".split()


def pointwise(roster,lag,data,grid,days):
    entry=roster.t.to_numpy()+1000*lag
    side=roster.side.to_numpy()
    frame=roster.copy()
    flagged=np.zeros(len(frame),bool)
    daily=flagged.copy()
    for name,at in [("entry",entry),("end",entry+30*M)]:
        slot=(at-ORIGIN)//M
        i=(at-START)//M
        _,price=pull(grid,at)
        opened=np.where(data[i,6]>0,data[i,0],0)
        frame[name]=price
        frame[name+"_open"]=opened
        frame[name+"_price"]=price!=opened
        flagged|=grid["suspect"][slot].astype(bool)
        daily|=days[slot//1440]
    frame["missing"]=(frame.entry==0)|(frame.end==0)
    gap=(frame.entry_open==0)|(frame.end_open==0)
    frame["flat"]=~frame.missing&frame.entry.eq(frame.end)
    frame["availability"]=frame.entry.eq(0).ne(frame.entry_open.eq(0))|frame.end.eq(0).ne(frame.end_open.eq(0))
    frame["right"]=~frame.missing&((frame.end-frame.entry)*side>0)
    frame["candle_right"]=~gap&((frame.end_open-frame.entry_open)*side>0)
    frame["changed"]=frame.entry_price|frame.end_price
    frame["removed"]=frame.right&~frame.candle_right
    frame["added"]=~frame.right&frame.candle_right
    frame["narrow"]=flagged|frame.missing
    frame["broad"]=daily|frame.narrow
    frame["lag"]=lag
    check(not (frame.changed&~frame.narrow).any(),"unexpected mark")
    frame[FIELDS]=frame[FIELDS].astype(np.int64)
    return frame


def summarize(df,meta):
    z=dict(meta,n=len(df))
    z.update({k:int(df[k].sum()) for k in FIELDS})
    for flag in ["narrow","broad"]:
        z[flag+"_min"]=int((df.right*(1-df[flag])).sum())
        z[flag+"_max"]=z[flag+"_min"]+z[flag]
    return z


def pairs(table):
    result=[]
    keys=["window","lag","side"]
    for (w,lag,s),sample in table.groupby(keys):
        m=sample.set_index("stage").loc["matched"]
        c=sample.set_index("stage").loc["controls"]
        check(m.n==c.n>0,"paired sample")
        d=dict(window=w,lag=lag,side=s,n=m.n,observed=(m.right-c.right)/m.n,
               candle=(m.candle_right-c.candle_right)/m.n)
        for flag in ["narrow","broad"]:
            d[flag+"_lo"]=(m[flag+"_min"]-c[flag+"_max"])/m.n
            d[flag+"_hi"]=(m[flag+"_max"]-c[flag+"_min"])/m.n
        result.append(d)
    return pd.DataFrame(result)


def run(folder,dest):
    verify("PAIR_MARKET","PAIR_LOCK","PAIR_QUALITY_DESIGN","PAIR_RESULTS")
    previous("months.json")
    check(digest(folder/"source.json")==digest(OLD/"months.json") and not dest.exists(),"input / destination")
    bars=load(folder,"perp.npy")
    roster=pd.read_csv(HERE/"rank-lock/decisions.csv.gz")
    root=HERE/"rank-market"
    with np.load(root/"first.npz",allow_pickle=False) as z:
        grid=dict(z)
    days=pd.read_csv(root/"days.csv")
    unusual=days.records.ne(days.candle_trades).to_numpy()
    stages=filters(roster)
    detail=[]
    tables=[]
    for lag in MAIN:
        frame=pointwise(roster,lag,bars,grid,unusual)
        detail.append(frame.loc[frame.changed==1])
        for k in STAGES:
            part=frame[stages[k]]
            for name,s in SIDES.items():
                current=part[part.side.eq(s)] if s else part
                for w,data in current.groupby("window"):
                    tables.append(summarize(data,dict(window=w,stage=k,side=name,lag=lag)))
    table=pd.DataFrame(tables)
    base=pd.read_csv(HERE/"rank-results/stages.csv")
    check(len(table)==72,"stage count")
    joined=base.merge(table,on=["window","lag","side","stage"],validate="1:1")
    check(len(joined)==len(table) and all(joined[k+"_x"].equals(joined[k+"_y"])
          for k in ["n","right","missing","flat"]),"archived outcomes")
    changes=pd.concat(detail,ignore_index=True)
    bounds=pairs(table)
    dest.mkdir()
    save(table,dest/"ranges.csv")
    save(bounds,dest/"difference.csv")
    save(changes,dest/"changed.csv")
    print(len(changes),int(changes.added.sum()),int(changes.removed.sum()),len(table),len(bounds))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
