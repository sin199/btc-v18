"""Keep alert identity and direction fixed throughout the full integer-second delivery range."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .quotes import windows,LAGS
from .measurement import cash
from .source import check,save
from .tape import roster

DELAY = np.arange(60,391)
JITTER = (DELAY>=180)&(DELAY<=360)


def strip(raw,shift):
    # Reverse minimum of the indices of observed seconds. The 10th second is excluded.
    grid = np.arange(len(DELAY)+9)
    slab = raw[:,60+shift:400+shift,:2]
    check(slab.shape[1]==len(grid),"interval margin")
    first = np.minimum.accumulate(np.where(slab[:,:,0]>0,grid,len(grid))[:,::-1],axis=1)[:,::-1]
    which = first[:,:len(DELAY)]
    ok = which<grid[:len(DELAY)]+10
    selected = slab[np.arange(len(slab))[:,None],np.where(ok,which,0)]
    return np.where(ok,selected[:,:,1],0),np.where(ok,selected[:,:,0],0)


def cost(start,finish,d):
    px,ts = start
    py,te = finish
    sign = np.broadcast_to(d[:,None],px.shape)
    values = cash(px.ravel(),py.ravel(),ts.ravel(),te.ravel(),sign.ravel())
    values = {key:val.reshape(px.shape) for key,val in values.items()}
    values["right"] = ((py-px)*sign>0)&values["priced"]
    values["flat"] = (px==py)&values["priced"]
    values["missing"] = ~values["priced"]
    return values


def stats(ids,a):
    matrix = {}
    n = len(a["right"])
    for field,x in a.items():
        matrix[field] = np.nanmean(x,axis=0) if field.endswith("_bp") else x.sum(0)
    return pd.DataFrame(dict(**ids,lag=DELAY,after_decision=DELAY-60,n=n,**matrix))


def stability(ids,t,d,results):
    right = results["right"][:,JITTER]
    count = right.sum(1)
    flag = count==181
    neither = count==0
    edge = right[:,0]&right[:,-1]
    missed = np.where(flag,-1,(~right).argmax(1)+180)
    detail = pd.DataFrame(dict(**ids,t=t,direction=d,n_right=count,
                               first_nonhit=missed,both_endpoints=edge,interior_error=edge&~flag,
                               missing=results["missing"][:,JITTER].sum(1),flat=results["flat"][:,JITTER].sum(1)))
    total = results["right"].sum(0)
    budget = 600 if ids["window"]=="primary" else 120
    profile = dict(**ids,n=len(t),right_immediate=total[0],
                   right_180=total[120],right_360=total[300],right_390=total[-1],
                   min_right=total.min(),max_right=total.max(),always=flag.sum(),
                   never=neither.sum(),mixed=(~flag&~neither).sum(),both_endpoints=edge.sum(),
                   interior_error=(edge&~flag).sum(),min_required=7*budget//10,
                   can_retain_budget=len(t)>=budget,
                   upper_if_drop=min(int(total.max()),budget)/budget if len(t)>=budget else np.nan)
    if ids["group"]!="all":
        for key in ("min_required","can_retain_budget","upper_if_drop"):
            del profile[key]
    return detail,profile


def split(ids,d,start,finish):
    rows = []
    for a,b in [(60,180),(180,360)]:
        y0,y1 = start[0][:,a-60],start[0][:,b-60]
        z0,z1 = finish[0][:,a-60],finish[0][:,b-60]
        ref = (d*(z0-y0)>0)&(z0>0)&(y0>0)
        for x,entry in [(y0,a),(y1,b)]:
            for y,end in [(z0,a),(z1,b)]:
                ok = (x>0)&(y>0)
                right = (d*(y-x)>0)&ok
                rows.append(dict(**ids,from_lag=a,to_lag=b,entry_lag=entry,end_lag=end+1800,
                                 n=len(d),right=right.sum(),lost=(ref&~right).sum(),
                                 gained=(~ref&right).sum(),unpriced=(~ok).sum()))
    return rows


def run(cache,tape,market,dest):
    check(not dest.exists(),"new timing output")
    t,x,_ = windows(cache,tape)
    first,last = strip(x,0),strip(x,1800)
    del x
    # Verify raw timestamps, not just the binary result.
    q = pd.read_csv(market/"quotes.csv.gz")
    for lag in LAGS:
        g = q[q.lag==lag].sort_values("t")
        np.testing.assert_array_equal(g.t,t)
        for k,v in zip(("entry","entry_ms","end","end_ms"),[*first,*last],strict=True):
            np.testing.assert_array_equal(g[k],v[:,lag-60])
    sent,_ = roster()
    summary,records,stages,details = [],[],[],[]
    for (w,m),g in sent.groupby(["window","clock"]):
        use = t.searchsorted(g.t.values)
        base = tuple(z[use] for z in first)
        target = tuple(z[use] for z in last)
        side = g.direction.to_numpy()
        full = cost(base,target,side)
        for name,d in [("all",0),("long",1),("short",-1)]:
            pick = side==d if d else np.ones(len(g),bool)
            data = {k:z[pick] for k,z in full.items()}
            keys = dict(window=w,method=m,group=name)
            records.append(stats(keys,data))
            single,profile = stability(keys,g.t.to_numpy()[pick],side[pick],data)
            summary.append(profile)
            if d==0:
                details.append(single)
            stages.extend(split(keys,side[pick],tuple(z[pick] for z in base),tuple(z[pick] for z in target)))
    dest.mkdir(parents=True)
    save(pd.concat(records,ignore_index=True),dest/"grid.csv.gz")
    save(pd.concat(details,ignore_index=True),dest/"stability.csv.gz")
    save(pd.DataFrame(summary),dest/"summary.csv")
    save(pd.DataFrame(stages),dest/"switch.csv")
    print(pd.DataFrame(summary).query('group=="all"').to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
