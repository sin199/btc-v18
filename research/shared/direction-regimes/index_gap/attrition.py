"""Trace each reference wave back through mutually exclusive availability and scoring losses."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from onset_clock.source import load
from onset_clock.features import finish_sum,shock
from .base import OLD,HERE,SPANS,M,MAIN,START,WAVES,save,digest,verify,previous,check

FILTERS=("calendar","complete","quiet","candidate","ranked","local","merged")
LOSSES=("boundary","history","range","clock","rank","local_cooldown","global_cooldown")
METHODS=("Z","O","F","U")


def streams(folder,window):
    lo,stop=SPANS[window]
    t=np.arange(lo,stop-37*M+1,M)
    i=(t-START)//M
    p,s=(load(folder,k+".npy") for k in ("perp","spot"))
    complete=(finish_sum(p[:,4]<=0,i,61)==0)&(finish_sum(s[:,4]<=0,i-2,61)==0)
    high=np.lib.stride_tricks.sliding_window_view(p[i[0]-10:i[-1]+1,1],11).max(axis=1)
    low=np.lib.stride_tricks.sliding_window_view(p[i[0]-10:i[-1]+1,2],11).min(axis=1)
    quiet=complete&(500*high<=501*low)
    data=dict(calendar=t,complete=t[complete],quiet=t[quiet])
    state=pd.read_csv(OLD/"locked/states.csv.gz").query("window==@window")
    for clock,ok in (("K",shock(p[:,6],i)),("V",shock(p[:,4],i)),("C",(i+1)%5==0)):
        seen=state.t[state.clock==clock].to_numpy()
        check(np.array_equal(t[quiet&ok],seen),"raw clock "+clock)
    check(state.groupby("t").direction.nunique().eq(1).all() and state.direction.abs().eq(1).all(),"distinct signs")
    ranked=(state.prior>=100)&(state["ge"]<48)
    check((ranked==state.reason.isin(["send","cooldown"])).all(),"rank decision")
    signs={}
    for key,f in [("candidate",state),("ranked",state[ranked]),("local",state[state.reason=="send"])]:
        signs[key]=f.drop_duplicates("t").set_index("t").direction
    decisions=pd.read_csv(HERE/"timing-lock.csv").query("window==@window")
    signs["merged"]=decisions.set_index("t").U_sent
    for k in METHODS:
        x=decisions.set_index("t")[k+"_sent"]
        signs[k]=x[x!=0]
    for name,frame in signs.items():
        data[name]=frame.index.to_numpy()
        check(frame.index.is_monotonic_increasing and frame.index.is_unique,"order")
    return data,signs


def counts(series,a,b):
    check((b>=a).all(),"time interval")
    return np.searchsorted(series,b,side="right")-np.searchsorted(series,a,side="left")


def categories(d,names):
    first=np.full(len(d),"covered",dtype="U22")
    for name,loss in reversed(list(zip(FILTERS,names,strict=True))):
        first[d[name].eq(0).to_numpy()]=loss
    return first


def run(folder,dest):
    verify("ATTRITION_DESIGN","LOCK","TIMING_LOCK","TIMING_RESULTS")
    previous("locked/states.csv.gz","months.json")
    check(digest(folder/"source.json")==digest(OLD/"months.json"),"source")
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","reference")
    waves=pd.read_csv(WAVES)
    original=pd.read_csv(HERE/"timing-results/coverage.csv").set_index(["window","lag","edge","method","group"])
    reports=[]
    trace=[]
    composition=[]
    for w in SPANS:
        data,directions=streams(folder,w)
        events=waves.loc[waves.window==w,["window","touch","side"]].sort_values("touch").reset_index(drop=True)
        truth=events.side.to_numpy()
        for lag in MAIN:
            for edge in [0,59]:
                until=events.touch.to_numpy()+(edge-lag)*1000
                a,b=until-30*M,until-5*M
                table=events.assign(lag=lag,edge=edge)
                for k,v in data.items():
                    table[k]=counts(v,a,b)
                for k,v in directions.items():
                    n=counts(v.index[v==1].to_numpy(),a,b)
                    table[k+"_same"]=np.where(truth==1,n,table[k]-n)
                check((np.diff(table[list(FILTERS)].to_numpy(),axis=1)<=0).all(),"non-nested records")
                check((table.merged<=1).all(),"global limit")
                table["loss"]=categories(table,LOSSES)
                trace.append(table)
                for group,side in [("all",0),("up",1),("down",-1)]:
                    block=table.loc[truth==side] if side else table
                    labels=dict(window=w,lag=lag,edge=edge,group=group)
                    total=len(block)
                    for k in directions:
                        sa=block[k+"_same"]>0
                        op=block[k]>block[k+"_same"]
                        composition.append(dict(**labels,stage=k,total=total,empty=sum(~(sa|op)),
                            only_same=sum(sa&~op),only_against=sum(~sa&op),both=sum(sa&op)))
                    losses={k:int((block.loss==k).sum()) for k in LOSSES}
                    for method in METHODS:
                        n=block[method]
                        reported=dict(aligned=int(block[method+"_same"].sum()),
                            opposite=int((n-block[method+"_same"]).sum()),silent=int((block.merged-n).sum()))
                        r=original.loc[w,lag,edge,method,group]
                        check(r.total==total and r.outside==sum(losses.values()) and
                              all(r[k]==v for k,v in reported.items()) and
                              total==sum(losses.values())+sum(reported.values()),"old partition")
                        reports.append(dict(**labels,method=method,total=total,**losses,**reported))
    check(not dest.exists(),"new output")
    dest.mkdir()
    details=pd.concat(trace,ignore_index=True)
    save(details,dest/"waves.csv.gz")
    save(pd.DataFrame(reports),dest/"reasons.csv")
    save(pd.DataFrame(composition),dest/"signs.csv")
    print(len(details),len(reports),len(composition))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
