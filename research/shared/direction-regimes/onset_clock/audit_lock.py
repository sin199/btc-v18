"""Reconstruct every vote from raw minutes. Does not import the production of the lock."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import root

BASE = Path(__file__).resolve().parent
LOCK = BASE/"locked"
MIN = 60_000
DAY = 86_400_000
START = 1638316800000
CUTS = [int(pd.Timestamp(str(y)+f"-{m:02d}-01",tz="UTC").timestamp())*1000
        for y,m in [(2023,12),(2024,6),(2024,12),(2025,6),(2025,12),(2026,6),(2026,12)]]
SLIDE = np.lib.stride_tricks.sliding_window_view


def require(ok, what):
    if not ok:
        raise ArithmeticError(what)


def inputs(p,s):
    # Look for the most recent invalid minute on each venue at its own observation time.
    ar = np.arange(len(p))
    gap_p = np.maximum.accumulate(np.where(p[:,4]<=0,ar,-1))
    gap_s = np.maximum.accumulate(np.where(s[:,4]<=0,ar,-1))
    a = ar[62:]
    valid = (gap_p[a]<a-60)&(gap_s[a-2]<a-62)
    hi = SLIDE(p[:,1],11).max(1)[52:]
    lo = SLIDE(p[:,2],11).min(1)[52:]
    j = a[valid & (1000*(hi-lo)<=2*lo)]

    def first_flip(values):
        history = np.convolve(values,np.ones(30,dtype=np.int64),mode="valid")
        yes = values[30:]*15>=history[:-1]
        return yes[j-30] & ~yes[j-31]
    flags = np.column_stack((first_flip(p[:,6]),first_flip(p[:,4]),((START+j*MIN+MIN)%(5*MIN))==0))
    take = flags.any(1)
    ix, want = j[take],flags[take]
    stats = {"by_clock":dict(zip("KVC",map(int,want.sum(0)),strict=True)),"union":len(ix),
             "total":len(p),"warmup":62,"incomplete":int((~valid).sum()),"quiet_and_complete":len(j)}
    return ix,want,stats


def rebuild(p,s,ix):
    a = p[ix[:,None]-np.arange(61,-1,-1)]
    b = s[ix[:,None]-np.arange(62,1,-1)]
    require((a[:,1:,4]>0).all() and (b[:,:,4]>0).all(),"missing observation")
    def change(z,m):
        return (z[:,-1,3]-z[:,-m-1,3])*10000/z[:,-m-1,3]
    def pressure(z,m):
        q,v = z[:,-m:,4:6].sum(1).T
        return (v-(q-v))/q
    col = [change(a,k) for k in [1,5,15,60]] + [pressure(a,k) for k in [1,5,15]]
    for m in (11,60):
        u = a[:,-m:,1].max(1)
        l = a[:,-m:,2].min(1)
        col.append(np.where(u==l,0.5,(a[:,-1,3]-l)/np.maximum(1,u-l)))
    col.extend([(u-l)*10000/l,pressure(b,5),pressure(b,15),change(b,5)-change(a[:,:-2],5)])
    prices = b[:,1:,3]/a[:,:-2,3]
    col.append((prices[:,-1]/prices.mean(1)-1)*10000)
    for number in (4,6):
        col.append(np.log1p(a[:,-1,number]*30/a[:,-31:-1,number].sum(1)))
    col.append((col[-1]-col[-2])*pressure(a,1))
    return np.column_stack(col)


def logistic(v):
    return 1/(1+np.exp(-v))


def refit(z,y):
    # Powell hybrid minimization of the first-order residual via numerical differences.
    # No shared Newton iteration, analytic Hessian or starting weights.
    def fun(theta):
        residual = logistic(z@theta)-y
        grad = (residual@z)
        grad[1:] += 50*theta[1:]
        return grad
    fit = root(fun,np.zeros(z.shape[1]),method="hybr",options={"xtol":1e-11})
    residual = float(np.max(np.abs(fun(fit.x))))
    require(np.isfinite(fit.x).all() and residual<1e-6, ("fit",fit.message,residual))
    return fit.x,residual


def refit_block(x,train,up,dn,rank,stored,stats):
    outputs = {}
    for name,d in [("full",17),("U",15)]:
        fit = stored[name]
        # Explicit column-wise reductions. The small roundoff difference is bounded below.
        obs = np.asfortranarray(x[train,:d])
        mu = obs.mean(0)
        sd = obs.std(0)
        sd[sd==0] = 1
        np.testing.assert_allclose(mu,fit["mean"],rtol=1e-11,atol=1e-11)
        np.testing.assert_allclose(sd,fit["sd"],rtol=1e-11,atol=1e-11)
        z = np.c_[np.ones(len(train)),np.clip((obs-mu)/sd,-4,4)]
        q = np.c_[np.ones(len(rank)),np.clip((x[rank,:d]-mu)/sd,-4,4)]
        probabilities = []
        for lab,goal in [("up",up),("down",dn)]:
            w,r = refit(z,goal)
            err = float(abs(w-fit[lab]).max())
            require(err<1e-8, ("weights",err))
            probabilities.append(logistic(q@w))
            stats["max_abs_coefficient_error"] = max(stats["max_abs_coefficient_error"],err)
            stats["max_abs_gradient"] = max(stats["max_abs_gradient"],r)
            stats["heads"] += 1
        outputs[name] = np.rint((probabilities[0]-probabilities[1])*100_000_000).astype(np.int64)
    return outputs["full"],outputs["U"]


def decisions(t,score,begin,last_sent):
    # Direct comparisons instead of a rolling order statistic.
    history,ge,status = np.zeros(len(t),int),np.zeros(len(t),int),np.full(len(t),"rank",dtype=object)
    for sign in (1,-1):
        pos = np.flatnonzero(score*sign>0)
        when,level = t[pos],score[pos]*sign
        start = np.searchsorted(when,when-120*DAY)
        history[pos] = np.arange(len(pos))-start
        for j in range(when.searchsorted(begin),len(when)):
            ge[pos[j]] = np.count_nonzero(level[start[j]:j]>=level[j])
    passed = (t>=begin)&(history>=100)&(ge<48)
    status[history<100] = "short_history"
    status[score==0] = "flat"
    for k in np.flatnonzero(passed):
        if t[k]-last_sent>=60*MIN:
            status[k] = "send"
            last_sent = t[k]
        else:
            status[k] = "cooldown"
    return history,ge,status,last_sent


def validate(folder,dest):
    for item in ("DESIGN","LOCK"):
        for line in (BASE/(item+".sha256")).read_text().splitlines():
            h,filename = line.split()
            require(sha256((BASE/filename).read_bytes()).hexdigest()==h,filename)
    p,s = [np.load(folder/(c+".npy"),mmap_mode="r",allow_pickle=False) for c in ["perp","spot"]]
    i,labels,stats = inputs(p,s)
    models = json.loads((LOCK/"models.json").read_text())
    require(stats==models["candidate"],stats)
    t = START+i*MIN
    x = np.vstack([rebuild(p,s,v) for v in np.array_split(i,25)])
    log = pd.read_csv(LOCK/"states.csv.gz")
    periods = pd.read_csv(LOCK/"training.csv")
    require(len(models["fits"])==len(periods)==6,"block count")
    seen = np.zeros(len(log),int)
    data = dict(heads=0,max_abs_coefficient_error=0.,max_abs_gradient=0.,
                candidate_union=len(t),by_clock=stats["by_clock"],examined_rows=0,blocks=[],
                score_rounding_changes=0,ablation_rounding_changes=0)
    cool = dict.fromkeys("KVC",0)
    for j,(b,e) in enumerate(zip(CUTS[:-1],CUTS[1:],strict=True)):
        window = "primary" if j<5 else "recent"
        end = CUTS[-2 if j<5 else -1]
        lo = b-661*DAY
        cutoff = b-121*DAY
        left,right = t.searchsorted(lo),t.searchsorted(cutoff-36*MIN)
        all_train = np.arange(left,right)
        complete = np.ones(len(all_train),bool)
        for h in range(37):
            complete &= p[i[all_train]+h,4]>0
        train = all_train[complete]
        r = i[train]
        a = np.sign(p[r+33,0]-p[r+3,0])
        c = np.sign(p[r+36,0]-p[r+6,0])
        up,dn = a+c==2,a+c==-2
        meta = dict(block=b,lo=lo,cutoff=cutoff,rank_start=b-120*DAY,first=t[train[0]],
                    last=t[train[-1]],n=len(train),discarded=len(all_train)-len(train),
                    long=up.sum(),short=dn.sum())
        require(periods.iloc[j].to_dict()==meta and models["fits"][j]["block"]==b,"label or split")
        rank = np.flatnonzero((t>=b-120*DAY)&(t<e)&(t+37*MIN<=end))
        margin = int((t[rank[0]]-t[train[-1]])//MIN-37)
        require(margin>=1440,"embargo")
        full,other = refit_block(x,train,up,dn,rank,models["fits"][j],data)
        data["blocks"].append(dict(block=b,training=len(train),rank_pool=len(rank),
                                    train_label_to_first_rank_minutes=margin))
        for col,method in enumerate("KVC"):
            mask = labels[rank,col]
            times,score,tie = t[rank[mask]],full[mask],other[mask]
            n,g,reason,cool[method] = decisions(times,score,b,cool[method])
            current = times>=b
            table = log[(log.block==b)&(log.clock==method)].sort_values("t")
            require(table.window.eq(window).all(),"time window")
            seen[table.index] += 1
            for key,v in [("t",times),("direction",np.sign(score)),("U",np.sign(tie)),
                          ("prior",n),("ge",g),("reason",reason)]:
                np.testing.assert_array_equal(table[key].values,v[current],err_msg=method+key)
            for field,series,key in [("score",score,"score_rounding_changes"),
                                     ("score_U",tie,"ablation_rounding_changes")]:
                delta = abs(table[field].values-series[current])
                require((delta<=1).all(),"integer score drift")
                data[key] += int(np.count_nonzero(delta))
            r1,r15,f5 = np.sign(x[rank[mask][current]][:,[0,2,5]]).T
            v = np.ones_like(r1)
            np.testing.assert_array_equal(table.iloc[:,-8:].values,np.c_[v,-v,r1,-r1,r15,-r15,f5,-f5])
            data["examined_rows"] += len(table)
        print("validated block",j+1,len(train),margin,flush=True)
    require((seen==1).all(),"extra rows")
    picked = log[log.reason=="send"][["clock","window","t","direction"]]
    prev = pd.read_csv(BASE.parent/"position/locked/votes.csv.gz")
    older = prev[prev.panel=="H"][["panel","window","t","O"]].copy()
    older.columns = picked.columns
    sends = pd.concat([picked,older]).sort_values(["t","clock"],ignore_index=True)
    pd.testing.assert_frame_equal(sends,pd.read_csv(LOCK/"selected.csv"))
    data.update(verified_sends=len(sends),verified_cooldown=int(log.reason.eq("cooldown").sum()),
                disposition_or_direction_mismatches=0)
    with dest.open("x") as f:
        json.dump(data,f,indent=2,sort_keys=True)
        f.write("\n")


if __name__=="__main__":
    validate(*map(Path,sys.argv[1:]))
