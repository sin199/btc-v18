"""Keep one vote per reminder. A delay grid describes sensitivity, never extra sample size."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,WAVES,SPANS,M,verify,check,save,digest
from .seconds import GRID,CASH

METRICS=("right","first","lead","joint")
METHODS=("X","B_on_X","O","Z","F","U","X_on_Z")
CONTRASTS=(("X","B_on_X"),("Z","O"),("Z","F"))


def calls():
    a=pd.read_csv(HERE/"locked/calls.csv")
    b=pd.read_csv(HERE/"timing-lock.csv")
    check(a.t.equals(b.t) and a.old.equals(b.old),"locked calendar order")
    d=a[["t","window"]].assign(X=a.X_sent,B_on_X=np.where(a.X_sent!=0,a.B_raw,0))
    for name in METHODS[2:]:
        d[name]=b[name+"_sent"]
    check(np.array_equal(d.X!=0,d.B_on_X!=0) and np.array_equal(d.Z!=0,d.X_on_Z!=0)
          and np.array_equal(d.X!=0,d.O!=0),"missing sign cannot change a fixed roster")
    return d


def pack(data,calendar):
    n=len(calendar)
    check(np.array_equal(data.t,np.repeat(calendar.t.to_numpy(),len(GRID))) and
          np.array_equal(data.lag,np.tile(GRID,n)),"grid key")
    reshape=lambda a:np.asarray(a).reshape(n,-1)
    end=np.sign(data.end-data.entry)*data.priced
    first=data.first_side
    early=first*(data.pre_sec.lt(0)&data.hit_sec.ge(300)&data.hit_sec.lt(1800))
    truth=dict(right=reshape(end),first=reshape(first),lead=reshape(early),
               joint=reshape(first*(first==end)))
    info={name:reshape(data[name]) for name in ["priced","charged"]+[p+"_"+c for p in ("long","short") for c in CASH]}
    return truth,info


def observed_count(hits):
    n=hits.shape[1]
    return (hits.sum(axis=1),hits[:,0]&hits[:,-1])


def robust(answers,sign,k,window,method):
    """Strong upper bounds. A direction may be chosen in hindsight but not after seeing its delay."""
    out=[]
    for metric,z in answers.items():
        for setting in ("fixed","free"):
            hit=(z==sign[:,None]).sum(1) if setting=="fixed" else np.maximum(
                (z==1).sum(1),(z==-1).sum(1))
            perfect=int((hit==len(GRID)).sum())
            best=int(np.sort(hit)[-k:].sum()) if len(hit)>=k else None
            out.append(dict(window=window,method=method,metric=metric,side_rule=setting,
                            n=len(hit),need=k,always_available=perfect,always_max_70=perfect*10//7,
                            always_top_rate=min(1.,perfect/k) if best is not None else np.nan,
                            equal_top_hits=best,equal_top_rate=best/(k*len(GRID)) if best is not None else np.nan))
    return out


def grade(answers,info,calendar):
    grid=[]
    alerts=[]
    summary=[]
    upper=[]
    for w in SPANS:
        for name in METHODS:
            roster=(calendar.window==w)&(calendar[name]!=0)
            signs=calendar.loc[roster,name].to_numpy()
            truth={k:y[roster] for k,y in answers.items()}
            if name in ("U","X","Z"):
                upper.extend(robust(truth,signs,600 if w=="primary" else 120,w,name))
            details=dict(t=calendar.t[roster],d=signs,window=w,method=name)
            for group,d in (("all",0),("long",1),("short",-1)):
                picked=roster if d==0 else roster&(calendar[name]==d)
                side=calendar.loc[picked,name].to_numpy()
                n=len(side)
                check(n>0,"empty side")
                keys=dict(window=w,method=name,group=group,n=n)
                table=dict(**keys,lag=GRID,wait=GRID-60)
                table["untied"]=(answers["first"][picked]!=0).sum(axis=0)
                table["eligible"]=(answers["lead"][picked]!=0).sum(axis=0)
                table["priced"]=info["priced"][picked].sum(axis=0)
                table["charged"]=info["charged"][picked].sum(axis=0)
                costs={}
                for key in CASH:
                    r=np.where(side[:,None]>0,info["long_"+key][picked],info["short_"+key][picked])
                    table[key]=np.nanmean(r,axis=0)
                    costs[key]=float(np.nanmean(r))
                for k in METRICS:
                    success=answers[k][picked]==side[:,None]
                    total,ends=observed_count(success)
                    consistent=total==len(GRID)
                    mixed=(total>0)&~consistent
                    table[k]=success.sum(axis=0)
                    summary.append(dict(**keys,metric=k,hits=int(total.sum()),
                        uniform_rate=total.sum()/(n*len(GRID)),always=int(consistent.sum()),
                        never=int((total==0).sum()),mixed=int(mixed.sum()),both=int(ends.sum()),
                        interior_error=int((ends&mixed).sum()),min_correct=int(table[k].min()),
                        max_correct=int(table[k].max()),at_120=int(table[k][0]),at_300=int(table[k][-1]),
                        missing=n*len(GRID)-int(table["priced"].sum()),**costs))
                    if group=="all":
                        details[k+"_hits"]=total
                        details[k+"_ends"]=ends.astype(int)
                grid.append(pd.DataFrame(table))
            alerts.append(pd.DataFrame(details))
    caps=pd.DataFrame(upper)
    caps["equal_top_hits"]=caps.equal_top_hits.astype("Int64")
    return pd.concat(grid),pd.concat(alerts),pd.DataFrame(summary),caps


def differences(grid):
    out=[]
    for w in SPANS:
        for name,ref in CONTRASTS:
            part=grid[(grid.window==w)&(grid.group=="all")]
            a,b=(part[part.method==k].set_index("lag") for k in (name,ref))
            for key in METRICS:
                # Compare integer cross-products before computing the percentages to avoid false ties.
                delta=a[key]*b.n-b[key]*a.n
                gap=delta/(a.n*b.n)
                out.append(dict(window=w,method=name,reference=ref,metric=key,higher=(delta>0).sum(),
                                lower=(delta<0).sum(),tie=(delta==0).sum(),equal=gap.mean(),
                                minimum=gap.min(),maximum=gap.max()))
    return pd.DataFrame(out)


def coverage(calendar):
    check(digest(WAVES)=="1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d","population")
    waves=pd.read_csv(WAVES)
    rows=[]
    for w in SPANS:
        events=waves[waves.window==w]
        touch=events.touch.to_numpy()
        truth=events.side.to_numpy()
        check(np.min(np.diff(touch))>=60*M,"independent wave spacing")
        c=calendar[calendar.window==w]
        t=c.t.to_numpy()
        groups={"all":np.ones(len(events),bool),"up":truth==1,"down":truth==-1}
        signs=c[list(METHODS)].to_numpy()
        for lag in GRID:
            for edge in (0,59):
                delta=t+(lag-edge)*1000
                ix=np.searchsorted(touch,delta+5*M)
                mask=(ix<len(touch))&(touch[np.minimum(ix,len(touch)-1)]<=delta+30*M)
                linked=ix[mask]
                check(len(linked)==len(set(linked)),"wave reused")
                product=signs[mask]*truth[linked,None]
                for g,pick in groups.items():
                    n=int(pick.sum())
                    found=product[pick[linked]]
                    aligned=(found==1).sum(0)
                    wrong=(found==-1).sum(0)
                    for j,k in enumerate(METHODS):
                        rows.append(dict(window=w,method=k,lag=lag,edge=edge,group=g,total=n,possible=len(found),
                                         aligned=aligned[j],opposite=wrong[j],silent=len(found)-aligned[j]-wrong[j],
                                         outside=n-len(found),missed=n-aligned[j]))
    return pd.DataFrame(rows)


def run(paths,dest):
    verify("LOCK","TIMING_LOCK","RECEIPT_DESIGN")
    calendar=calls()
    data=pd.read_csv(paths/"paths.csv.gz",float_precision="round_trip")
    truth,info=pack(data,calendar)
    grid,alerts,summary,caps=grade(truth,info,calendar)
    dest.mkdir()
    for filename,table in [("grid.csv.gz",grid),("alerts.csv.gz",alerts),("summary.csv",summary),
                           ("bounds.csv",caps),("pairs.csv",differences(grid)),
                           ("waves.csv.gz",coverage(calendar))]:
        save(table,dest/filename)
        print(filename,len(table))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
