"""Validate integer-second summaries and upper bounds directly from the market table."""
from bisect import bisect_left
from collections import Counter
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,WAVES,digest,check,verify,dump
from .audit_grade import compare,rows

NAMES=["X","B_on_X","Z","F","U","X_on_Z","O"]
METRICS=["right","first","joint","lead"]


def decisions():
    fixed={}
    for a,b in zip(rows(HERE/"locked/calls.csv"),rows(HERE/"timing-lock.csv"),strict=True):
        check(a["t"]==b["t"],"frozen ordering")
        x=int(a["X_sent"])
        z=int(b["Z_sent"])
        fixed[int(a["t"])]=dict(window=a["window"],X=x,B_on_X=int(a["B_raw"]) if x else 0,
            Z=z,F=int(b["F_sent"]),U=int(a["old"]),X_on_Z=int(a["X_raw"]) if z else 0,
            O=int(a["old"]) if x else 0)
    return fixed


def raw(paths):
    z=pd.read_csv(paths/"paths.csv.gz")
    t=z.t.unique()
    check(len(t)==1701 and np.array_equal(z.t,np.repeat(t,181)) and
          np.array_equal(z.lag,np.tile(np.arange(180,361),len(t))),"path ordering")
    def shape(x):
        return np.asarray(x).reshape(len(t),181)
    terminal=np.where(z.end>z.entry,1,np.where(z.end<z.entry,-1,0))*z.priced
    timely=(z.pre_sec==-1)&z.hit_sec.between(300,1799)
    first=z.first_side
    paths=dict(right=shape(terminal),first=shape(first),joint=shape(terminal*(terminal==first)),
               lead=shape(first*timely),priced=shape(z.priced),charged=shape(z.charged))
    for col in ("long_gross","long_funding","long_net","short_net","long_stress","short_stress"):
        paths[col]=shape(z[col])
    return t,paths


def read(path,keys):
    data={}
    for r in rows(path):
        k=tuple(r[s] for s in keys.split())
        check(k not in data,k)
        data[k]=r
    return data


def stats(fixed,paths,folder):
    t,z=raw(paths)
    alerts=read(folder/"alerts.csv.gz","window method t")
    groups=read(folder/"summary.csv","window method group metric")
    grid=read(folder/"grid.csv.gz","window method group lag")
    caps=read(folder/"bounds.csv","window method metric side_rule")
    paired=read(folder/"pairs.csv","window method reference metric")
    counts=dict(alerts=len(alerts),summaries=len(groups),grid=len(grid),bounds=len(caps),contrasts=len(paired))
    sets={}
    for w,k in (("primary",600),("recent",120)):
        for name in NAMES:
            mask=np.asarray([fixed[s][name] if fixed[s]["window"]==w else 0 for s in t])
            for group,d in (("all",0),("long",1),("short",-1)):
                i=np.nonzero(mask==d if d else mask)[0]
                n=len(i)
                signs=mask[i,None]
                data={}
                for key in METRICS:
                    times=z[key][i]
                    hits=signs*times>0
                    per_event=np.count_nonzero(hits,axis=1)
                    data[key]=np.count_nonzero(hits,axis=0)
                    both=hits[:,0]&hits[:,-1]
                    correct=np.count_nonzero(hits.all(1))
                    missed=np.count_nonzero(~hits.any(1))
                    fact=dict(n=n,hits=int(per_event.sum()),uniform_rate=hits.mean(),always=correct,
                        never=missed,mixed=n-correct-missed,both=both.sum(),
                        interior_error=np.sum(both&(~hits[:,1:-1]).any(1)),min_correct=data[key].min(),
                        max_correct=data[key].max(),at_120=hits[:,0].sum(),at_300=hits[:,-1].sum(),
                        missing=np.count_nonzero(z["priced"][i]==0))
                    for c in ("net","stress","gross","funding"):
                        plus=z["long_"+c][i]
                        minus=-plus if c in ("gross","funding") else z["short_"+c][i]
                        v=np.where(signs==1,plus,minus)
                        fact[c]=np.nanmean(v)
                        data[c]=np.nanmean(v,axis=0)
                    compare(groups.pop((w,name,group,key)),fact,"summary")
                    if group!="all":
                        continue
                    sets[w,name,key]=(data[key],n)
                    for j,row in enumerate(i):
                        alert=alerts[(w,name,str(t[row]))]
                        compare(alert,dict(d=mask[row],**{key+"_hits":per_event[j],key+"_ends":both[j]}),"event")
                    if name not in ("X","U","Z"):
                        continue
                    for option in ("fixed","free"):
                        available=per_event if option=="fixed" else np.maximum(per_event,
                            np.count_nonzero(signs*times<0,axis=1))
                        stable=sum(int(j==181) for j in available)
                        best=sum(sorted(map(int,available),reverse=True)[:k]) if n>=k else None
                        info=dict(n=n,need=k,always_available=stable,always_max_70=stable*10//7,
                                  always_top_rate=min(stable,k)/k if best is not None else None,
                                  equal_top_hits=best,equal_top_rate=best/(181*k) if best is not None else None)
                        compare(caps.pop((w,name,key,option)),info,"direction bound")
                if group=="all":
                    for row in i:
                        alerts.pop((w,name,str(t[row])))
                for a,b in (("untied","first"),("eligible","lead"),("priced","priced"),("charged","charged")):
                    data[a]=np.count_nonzero(z[b][i],axis=0)
                for j in range(181):
                    counts_here={key:value[j] for key,value in data.items()}
                    compare(grid.pop((w,name,group,str(180+j))),dict(n=n,wait=120+j,**counts_here),"grid")
        for name,reference in (("X","B_on_X"),("Z","O"),("Z","F")):
            for key in METRICS:
                x,s=sets[w,name,key]
                y,u=sets[w,reference,key]
                v=(x*u-y*s)/(s*u)
                compare(paired.pop((w,name,reference,key)),dict(higher=sum(v>0),lower=sum(v<0),
                        tie=sum(v==0),minimum=v.min(),maximum=v.max(),equal=v.mean()),"contrast")
    check(not any((alerts,groups,grid,caps,paired)),"unchecked grid rows")
    return counts


def independent_wave_counts(fixed,folder):
    """Sweep the allowed delay interval of each event with an inclusive difference array."""
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","wave table")
    waves=list(rows(WAVES))
    report=read(folder/"waves.csv.gz","window method group lag edge")
    size=len(report)
    for w in ("primary","recent"):
        t=sorted(i//1000 for i,z in fixed.items() if z["window"]==w)
        for edge in (0,59):
            total=Counter()
            delta=np.zeros((len(NAMES),2,3,182),int)
            for q in waves:
                if q["window"]!=w:
                    continue
                y=int(q["side"])
                total[y]+=1
                touch=int(q["touch"])//1000+edge
                ix=bisect_left(t,touch-2160)
                if ix==len(t) or t[ix]>touch-480:
                    continue
                lo=max(180,touch-t[ix]-1800)-180
                end=min(360,touch-t[ix]-300)-179
                for j,k in enumerate(NAMES):
                    flag=fixed[t[ix]*1000][k]*y
                    bucket=(j,int(y<0),flag+1)
                    delta[bucket+(lo,)]+=1
                    delta[bucket+(end,)]-=1
            states=delta.cumsum(axis=3)
            check(np.all(states[:,:,:,-1]==0),"inclusive end")
            for j,k in enumerate(NAMES):
                for g,labels in (("all",[1,-1]),("up",[1]),("down",[-1])):
                    group=np.sum([states[j,int(y<0)] for y in labels],axis=0)
                    n=sum(total[y] for y in labels)
                    for pos in range(181):
                        lag=180+pos
                        wrong,none,correct=group[:,pos]
                        possible=wrong+none+correct
                        r=report.pop((w,k,g,str(lag),str(edge)))
                        compare(r,dict(total=n,aligned=correct,opposite=wrong,possible=possible,
                            missed=n-correct,outside=n-possible,silent=none),"wave counts")
    check(size==15204 and not report,"missing wave checks")
    return size


def run(paths,folder,dest):
    verify("LOCK","TIMING_LOCK","RECEIPT_DESIGN")
    fixed=decisions()
    report=stats(fixed,paths,folder)
    report.update(waves=independent_wave_counts(fixed,folder),errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
