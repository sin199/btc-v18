"""Direct enumeration of all windows with independently calculated minute gates and cooldowns."""
from collections import Counter,defaultdict
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_grade import rows
from .base import HERE,OLD,START,SPANS,M,WAVES,check,digest,verify,previous,dump
from onset_clock.source import load

SIGNS="candidate ranked local merged Z O F U".split()
STEPS="calendar complete quiet".split()+SIGNS[:4]
REASONS="boundary history range clock rank local_cooldown global_cooldown".split()


def clocks(folder):
    previous("locked/states.csv.gz","months.json")
    check(digest(folder/"source.json")==digest(OLD/"months.json"),"market identity")
    p,s=(load(folder,key+".npy") for key in ("perp","spot"))
    n=len(p)
    eligible=np.zeros(n,dtype=bool)
    for start,stop in SPANS.values():
        eligible[(start-START)//M:(stop-START)//M-36]=True
    def rolling(x,period,op):
        return getattr(pd.Series(x).rolling(period),op)().to_numpy()
    complete=eligible&(rolling(p[:,4],61,"min")>0)&(np.roll(rolling(s[:,4],61,"min"),2)>0)
    tight=complete&(rolling(p[:,1],11,"max")*500<=rolling(p[:,2],11,"min")*501)
    def crossing(x):
        total=rolling(x,30,"sum")
        check(np.nanmax(total)*2<2**53 and np.max(x)*30<2**53,"exact rolling sum")
        over=x*30>=2*np.roll(total,1)
        return over&~np.roll(over,1)
    triggers={"K":crossing(p[:,6]),"V":crossing(p[:,4]),"C":(np.arange(n)%5)==4}
    remain={k:set(np.flatnonzero(tight&mask)) for k,mask in triggers.items()}
    side=np.zeros((n,len(SIGNS)),dtype=np.int8)
    next_ok=defaultdict(int)
    seen=0
    for r in rows(OLD/"locked/states.csv.gz"):
        i=(int(r["t"])-START)//M
        k=r["clock"]
        remain[k].remove(i)
        d=int(r["direction"])
        check(d in (-1,1) and side[i,0] in (0,d),"collision")
        seen+=1
        side[i,0]=d
        if r["reason"]=="rank":
            continue
        side[i,1]=d
        if i>=next_ok[k]:
            check(r["reason"]=="send","local clock")
            side[i,2]=d
            next_ok[k]=i+60
        else:
            check(r["reason"]=="cooldown","local suppression")
    check(not any(remain.values()),"missing raw candidates")
    calls={int(r["t"]):r for r in rows(HERE/"timing-lock.csv")}
    j=-60
    for i in np.flatnonzero(side[:,2]):
        if i-j<60:
            continue
        j=i
        row=calls.pop(int(i)*M+START)
        side[i,3]=side[i,2]
        side[i,4:]=[int(row[k+"_sent"]) for k in SIGNS[4:]]
        check(side[i,7]==side[i,3],"merged direction")
    check(not calls,"merged omissions")
    return np.column_stack((eligible,complete,tight)),side,seen


def run(folder,dest):
    verify("ATTRITION_RESULTS","TIMING_LOCK")
    inputs,signs,source=clocks(folder)
    cases={(r["window"],int(r["touch"])):int(r["side"]) for r in rows(WAVES) if r["window"] in SPANS}
    pending={(w,t,lag,s) for w,t in cases for lag in [180,360] for s in [0,59]}
    count=len(pending)
    totals=defaultdict(Counter)
    composition=defaultdict(Counter)
    for row in rows(HERE/"attrition/waves.csv.gz"):
        w,t,lag,edge=row["window"],int(row["touch"]),int(row["lag"]),int(row["edge"])
        pending.remove((w,t,lag,edge))
        side=cases[w,t]
        check(int(row["side"])==side,"reference direction")
        # Scan all feasible lags explicitly, keeping only observation minutes on the UTC grid.
        start=t+edge*1000-START-lag*1000
        minute=start//M
        idx=[i for i in range(minute-30,minute-4) if 5*M<=start-i*M<=30*M]
        a=inputs[idx].sum(axis=0).tolist()
        b=signs[idx]
        present=np.count_nonzero(b,axis=0).tolist()
        correct=np.count_nonzero(b==side,axis=0).tolist()
        for name,val in zip(STEPS[:3]+SIGNS+[tag+"_same" for tag in SIGNS],a+present+correct,strict=True):
            check(int(row[name])==val,("case",t,lag,edge,name))
        reason=next((tag for tag,num in zip(REASONS,a+present[:4],strict=True) if not num),"covered")
        check(reason==row["loss"],"first rejection")
        for group in ("all","up" if side==1 else "down"):
            for j,name in enumerate(SIGNS):
                key=(w,lag,edge,group,name)
                label=("empty" if not present[j] else "only_against" if not correct[j] else
                       "only_same" if present[j]==correct[j] else "both")
                composition[key][label]+=1
                if j>=4:
                    tag=reason
                    if reason=="covered":
                        tag="silent" if present[j]==0 else ("aligned" if correct[j] else "opposite")
                    totals[key][tag]+=1
    check(not pending,"wave coverage")
    out=dict(source_rows=source,cases=count,waves=len(cases),errors=0)
    for name,key,bins,fields in (("reasons","method",totals,REASONS+["silent","opposite","aligned"]),
                                 ("signs","stage",composition,["empty","only_same","only_against","both"])):
        out[name]=len(bins)
        for r in rows(HERE/"attrition"/(name+".csv")):
            values=bins.pop((r["window"],int(r["lag"]),int(r["edge"]),r["group"],r[key]))
            check(sum(values.values())==int(r["total"]) and all(int(r[k])==values[k] for k in fields),name)
        check(not bins,"missing summary")
    dump(out,dest)
    print(out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
