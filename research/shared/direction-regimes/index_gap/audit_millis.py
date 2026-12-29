"""Independent first-trade scan, bitmap envelopes and enumerated feasibility checks."""
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_grade import compare,rows
from .audit_seconds import assemble
from .audit_seconds_grade import decisions,read,NAMES
from .base import HERE,check,digest,dump,verify


def read_ticks(cache,requested):
    """Use a chunked CSV engine on the hashed archive, retaining all original ties."""
    data={t:[] for t in requested}
    days=read(HERE/"millis-ticks/days.csv","date")
    source=read(HERE/"seconds-days.csv","date")
    for key,rec in days.items():
        path=cache/(key[0]+".zip")
        check(digest(path)==rec["sha256"]==source[key]["sha256"],key)
        count=gaps=used=0
        last=None
        for f in pd.read_csv(path,usecols=["id","time","price"],dtype={"time":"int64","id":"int64","price":"float64"},
                             chunksize=300000):
            u=f.time.to_numpy()
            idx=f.id.to_numpy()
            if last:
                check(u[0]>=last[0] and idx[0]>last[1],"chunk order")
                gaps+=int(idx[0]!=last[1]+1)
            last=(u[-1],idx[-1])
            delta=np.diff(idx)
            check((delta>0).all() and (np.diff(u)>=0).all(),"timestamp or id order")
            gaps+=int(np.count_nonzero(delta>1))
            count+=len(f)
            for t in requested:
                if u[0]>=t+2220000 or u[-1]<t:
                    continue
                v=f[(f.time>=t)&(f.time<t+2220000)]
                cents=v.price.to_numpy()*100
                check(np.all(np.abs(cents-cents.round())<1e-5),"exact cents")
                used+=len(v)
                data[t].extend(zip(v.time.to_list(),cents.round().astype(np.int64).tolist(),strict=True))
        compare(rec,dict(bytes=path.stat().st_size,records=count,id_gaps=gaps,used=used),key)
        check(count==int(source[key]["records"]),key)
    return data,len(days)


def forward(t,trades):
    """Walk each millisecond. The earliest untouched print wins even if the next has the same time."""
    result=np.zeros((180001,4),dtype="<i8")
    for column,offset in [(0,180000),(2,1980000)]:
        j=0
        for i in range(180001):
            start=t+offset+i
            while j<len(trades) and trades[j][0]<start:
                j+=1
            if j<len(trades) and trades[j][0]-start<10000:
                result[i,column:column+2]=trades[j]
    return result


def residual(cache,need):
    counts=read(HERE/"millis-ticks/counts.csv","t")
    check({int(k[0]) for k in counts}==set(need),"residual keys")
    data,days=read_ticks(cache,need)
    for t,ticks in data.items():
        z=forward(t,ticks)
        rec=counts[(str(t),)]
        check(sha256(z.tobytes()).hexdigest()==rec["path_sha"],"exact paths")
        ok=(z[:,0]>0)&(z[:,2]>0)
        delta=z[ok,3]-z[ok,1]
        compare(rec,dict(valid_ms=len(delta),higher_ms=sum_bool(delta>0),lower_ms=sum_bool(delta<0),
                         flat_ms=sum_bool(delta==0),trades=len(ticks),low=delta.min(),high=delta.max()),t)
        if min(sum_bool(delta>0),sum_bool(delta<0)):
            minority=delta>0 if sum_bool(delta>0)<sum_bool(delta<0) else delta<0
            print("minority outcome length and number of runs",int(minority.sum()),
                  sum_bool(np.diff(np.r_[False,minority].astype(int))==1))
    return counts,days


def sum_bool(a):
    return int(np.count_nonzero(a))


def interval(block,offset):
    # Search backwards for the first print after the right endpoint of the bucket.
    next_trade=None
    out=[]
    for k in range(369,179,-1):
        u,p,h,l,count,_=map(int,block[k+offset])
        if k<360:
            check(next_trade is not None,"next reference")
            low=min(l,next_trade[1]) if count else next_trade[1]
            high=max(h,next_trade[1]) if count else next_trade[1]
        if count:
            next_trade=(u,p)
        if k<=360:
            check(next_trade is not None,"integer reference")
            if k==360:
                low=high=next_trade[1]
            out.append((next_trade[1],low,high))
    return np.array(out[::-1],dtype=np.int64).T


def reconstruct(cache,stamp):
    raw,_=assemble(cache,np.array(stamp))
    ref=read(HERE/"millis-cover/envelopes.csv","t")
    points=[]
    need=[]
    for t,x in zip(stamp,raw,strict=True):
        a,l,h=interval(x,0)
        b,m,k=interval(x,1800)
        grid,minimum,maximum=b-a,m-h,k-l
        extra=(not np.any(grid>0) and np.any(maximum>0)) or (not np.any(grid<0) and np.any(minimum<0))
        compare(ref.pop((str(t),)),dict(grid_min=min(grid),grid_max=max(grid),cover_min=min(minimum),
                                      cover_max=max(maximum),need_ticks=int(extra)),t)
        if extra:
            need.append(t)
        points.append((grid,minimum,maximum))
    check(not ref,"unvisited slot")
    return np.array(points),need


def retain(n,c,required=0):
    for kept in range(n,required-1,-1):
        if min(c,kept)*10>=kept*7:
            return kept
    return 0


def totals(fixed,points,counts):
    summary=read(HERE/"millis-results/ceiling.csv","window method group")
    separate=read(HERE/"millis-results/sides.csv","window method")
    prior=read(HERE/"seconds-results/summary.csv","window method group metric")
    ts=list(fixed)
    for w,quota,minimum in [("primary",600,100),("recent",120,20)]:
        for method in NAMES:
            caps=[]
            shortage=total=0
            for g,d in [("long",1),("short",-1),("all",0)]:
                indices=[i for i,t in enumerate(ts) if fixed[t]["window"]==w and fixed[t][method]!=0
                         and d in (0,fixed[t][method])]
                n=len(indices)
                sec=np.zeros(181,dtype=int)
                relaxed=sec.copy()
                any_seen=possible=0
                for i in indices:
                    t=ts[i]
                    side=fixed[t][method]
                    x,lo,hi=points[i]
                    good=x*side>0
                    sec+=good
                    any_seen+=int(good.any())
                    exists=good.any()
                    if (str(t),) in counts:
                        key="higher_ms" if side==1 else "lower_ms"
                        exists=int(counts[str(t),][key])>0
                    if exists:
                        possible+=1
                        relaxed+=(hi>0 if side==1 else lo<0)
                r=prior[w,method,g,"right"]
                check(n-int(r["never"])==any_seen and max(sec)==int(r["max_correct"]),"second check")
                goal=next(k for k in range(n+1) if k*10>=7*n)
                lack=max(0,goal-possible)
                compare(summary.pop((w,method,g)),dict(n=n,need=goal,common_sec=max(sec),
                    common_bin_upper=max(relaxed),per_alert_sec=any_seen,per_alert_ms=possible,
                    extra=possible-any_seen,unreachable=n-possible,shortfall=lack,max_rate=possible/n,
                    keep_common=retain(n,max(sec)),keep_bin_upper=retain(n,max(relaxed)),
                    keep_individual=retain(n,possible)),(w,method,g))
                if d:
                    shortage+=lack
                    total+=n
                    caps.append([retain(n,int(v),minimum) for v in [*sec,*relaxed,possible]])
            both=[a+b if a and b else 0 for a,b in zip(*caps,strict=True)]
            compare(separate.pop((w,method)),dict(quota=quota,total=total,min_each=minimum,
                    minimum_side_shortfall=shortage,common_keep=max(both[:181]),
                    common_ms_upper=max(both[181:-1]),independent_keep=both[-1]),method)
    check(not summary and not separate,"unvisited results")


def run(cache,zips,dest):
    verify("SUBSECOND_COVER","SUBSECOND_TICKS","SUBSECOND_RESULTS","TIMING_LOCK","LOCK","RECEIPT_RESULTS")
    fixed=decisions()
    points,need=reconstruct(cache,list(fixed))
    counts,days=residual(zips,need)
    totals(fixed,points,counts)
    result=dict(enclosures=len(fixed),covered_ms=180001*len(fixed),days_reparsed=days,
                matched_ms=180001*len(counts),groups=42,side_limits=14,errors=0)
    dump(result,dest)
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
