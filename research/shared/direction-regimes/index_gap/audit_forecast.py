"""Independent UTC sweep, exact threshold history, target replay and score equations."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import root
from scipy.special import expit

from onset_clock import audit_lock
from .base import M,DAY,START,OLD,HERE,check,dump,inputs,verify,previous
from .index import read


def roster(folder):
    previous("locked/selected.csv")
    frames=pd.read_csv(OLD/"locked/selected.csv").query("clock != 'H'")
    d={}
    for row in frames.itertuples():
        d.setdefault(row.t,[]).append((row.clock,row.window,row.direction))
    slots=pd.read_csv(folder/"calendar.csv")
    check(len(d)==len(slots),"calendar size")
    prev=-10**12
    accept=[]
    for rec,(t,votes) in zip(slots.itertuples(),sorted(d.items()),strict=True):
        check(t==rec.t and all(a[1]==rec.window and a[2]==rec.old for a in votes),"sources")
        check(rec.sources=="".join(sorted(a[0] for a in votes)),"members")
        if (t-prev)//60000>=60:
            prev=t
            accept.append(t)
        check((t==prev)==bool(rec.keep),"cooldown")
    calls=pd.read_csv(folder/"calls.csv")
    check(calls.t.tolist()==accept,"record loss")
    for f in ("old","sources","window"):
        check(calls[f].tolist()==slots[slots.keep==1][f].tolist(),f)
    return calls


def deviations(close,ref,row,minutes,scale):
    results=[]
    for ids in np.array_split(row,40):
        idx=ids[:,None]-minutes-np.arange(60,-1,-1)
        values=ref[np.maximum(0,idx)]
        g=np.full(values.shape,np.nan)
        seen=(idx>=0)&(values>0)
        numer=close[idx[seen]]*scale-values[seen]
        g[seen]=(numer/values[seen])*10000
        g[idx[:,0]<0,:]=np.nan
        now=g[:,-1]
        results.append(np.column_stack([np.sum(now[:,None]-g[:,:60],axis=1)/60,
                                        now-g[:,55],now-g[:,45]]))
    return np.concatenate(results)


def outcomes(p,i):
    check(i[-1]+36<len(p),"cut at label end")
    valid=np.ones(i.size,dtype=bool)
    for k in range(37):
        valid &= p[i+k,4]>0
    result=np.empty((2,i.size),dtype=int)
    for a,wait in enumerate([3,6]):
        j=i+wait
        anchor=p[j,0]
        delta=p[j+30,0]-anchor
        unresolved=np.ones(len(i),dtype=bool)
        side=np.zeros(len(i),dtype=int)
        for minute in range(30):
            up=(p[j+minute,1]-anchor)*500>=anchor
            dn=(anchor-p[j+minute,2])*500>=anchor
            side[unresolved&up&~dn]=1
            side[unresolved&dn&~up]=-1
            unresolved &= ~(up|dn)
        result[a]=np.where(side==np.sign(delta),side,0)
    return valid,np.where(result.sum(axis=0)==2,1,np.where(result.sum(axis=0)==-2,-1,0))


def solve(a,y):
    # Solve the penalized score equations using the Powell hybrid algorithm.
    n=a.shape[1]
    ridge=np.r_[0.,np.full(n-1,50.)]
    def f(w):
        return (expit(a@w)-y)@a+w*ridge
    def df(w):
        q=expit(a@w)
        return a.T@(a*(q*(1-q))[:,None])+np.diag(ridge)
    solution=root(f,np.zeros(n),jac=df,method="hybr",options={"xtol":1e-11})
    check(np.isfinite(solution.x).all() and np.max(np.abs(f(solution.x)))<1e-6,"fit residual")
    return solution.x


def audit_rank(scores,finite,records,tag):
    history={-1:[],1:[]}
    for s,ok,row in zip(scores,finite,records.to_dict("records"),strict=True):
        d=int(np.sign(s))
        pool=history.get(d,[])[-120:]
        n=len(pool)
        ge=len([p for p in pool if p>=abs(s)])
        warm=n<20
        allow=warm or ge<(n+1)//2
        expected="missing" if not ok else "tie" if not d else "warm" if warm else "send" if allow else "rank"
        pairs=dict(raw=d,ok=int(ok),prior=n,ge=ge,sent=d if allow else 0,reason=expected)
        for key,v in pairs.items():
            check(row[tag+"_"+key]==v,(row["t"],tag,key))
        if ok and d:
            history[d].append(abs(s))


def run(source,index,kind,locked,output):
    verify("DESIGN","INPUT","DAILY_CHECK")
    check(kind in ("original","repaired"),"index variant")
    p,s=inputs(source)
    ref=read(index,HERE/("index-source" if kind=="original" else "day-check"))
    roster_table=roster(locked)
    fits=json.loads((locked/"models.json").read_text())
    observed=pd.read_csv(locked/"training.csv")
    roster_i=((roster_table.t.to_numpy()-START)//M)
    ix,_,stats=audit_lock.inputs(p,s)
    check(stats==json.loads((locked/"facts.json").read_text())["base_grid"],"independent eligibility")
    islot=np.searchsorted(ix,roster_i)
    check(np.array_equal(ix[islot],roster_i),"grid")
    features=np.concatenate([audit_lock.rebuild(p,s,block) for block in np.array_split(ix,40)])
    cash=deviations(p[:,3],s[:,3],ix,2,1)
    indexcols=deviations(p[:,3],ref,ix,2,10**6)
    late=deviations(p[:,3],ref,roster_i,5,10**6)
    full=np.column_stack([features,cash,indexcols])
    v=pd.read_csv(locked/"features.csv.gz")
    check(v.t.tolist()==roster_table.t.tolist() and v.columns[1:24].tolist()==fits["fields"],"names")
    np.testing.assert_allclose(v.iloc[:,1:].to_numpy(),np.column_stack([full[islot],late]),
                               atol=2e-9,rtol=1e-10,equal_nan=True)
    expected=dict(fade15=-np.sign(features[islot,2]),trend15=np.sign(features[islot,2]),
                  fade60=-np.sign(features[islot,3]),repair=-np.sign(np.nan_to_num(indexcols[islot,0])))
    for k,vals in expected.items():
        check(np.array_equal(vals,roster_table[k]),k)
    boundaries=pd.date_range("2023-12-01","2026-12-01",freq="6MS",tz="UTC").as_unit("ms").asi8.tolist()
    end_i=(boundaries[-2]-DAY-START)//M
    history=ix[ix<=end_i-37]
    active,y=outcomes(p[:end_i],history)
    usable=active&np.isfinite(full[:len(history)]).all(1)
    check(len(observed)==len(fits["parameters"])==len(boundaries)-1,"six folds")
    predictions={k:np.zeros(len(islot),int) for k in "BXD"}
    possible={k:np.zeros(len(islot),bool) for k in "BXD"}
    heads=0
    max_error=0.
    for r,(a,b) in enumerate(zip(boundaries[:-1],boundaries[1:],strict=True)):
        row=observed.iloc[r]
        take=np.flatnonzero(usable & (START+(history+37)*M<=a-DAY))
        test=np.flatnonzero((roster_table.t>=a)&(roster_table.t<b))
        ys=y[take]
        ti=history[take]
        first=int(ti[0])*M+START
        last=int(ti[-1])*M+START
        want=dict(n=len(ys),first=first,last=last,gap_min=(a-last)//M-37,start=a,stop=b,cutoff=a-DAY,
                  slots=len(test),up=int((ys==1).sum()),down=int((ys==-1).sum()))
        check(all(v==row[k] for k,v in want.items()),"inconsistent split")
        check((roster_table.iloc[test].block==a).all() and row.gap_min>=1440,"time isolation")
        tag=sha256(np.array(list(zip(ti,ys,strict=True)),dtype="<i8").tobytes()).hexdigest()
        check(tag==row.labels_sha,"target vector")
        block=fits["parameters"][r]
        check(block["start"]==a and fits["source"]==kind,"fit block")
        for spec,width in (("B",20),("X",23)):
            data=np.asfortranarray(full[take,:width])
            mu=data.mean(0)
            sd=data.std(0)
            sd[sd==0]=1
            def design(x):
                return np.column_stack((np.ones(len(x)),np.maximum(-4,np.minimum((x-mu)/sd,4))))
            z=design(data)
            plus=solve(z,(ys==1).astype(float))
            minus=solve(z,(ys==-1).astype(float))
            for k,u in (("mean",mu),("sd",sd),("up",plus),("down",minus)):
                max_error=max(max_error,float(np.max(abs(np.asarray(block[spec][k])-u))))
            heads+=2
            for name in ([spec] if spec=="B" else ["X","D"]):
                x=full[islot[test],:width].copy()
                if name=="D":
                    x[:,-3:]=late[test]
                ok=np.isfinite(x).all(axis=1)
                q=design(x[ok])
                diff=1/(1+np.exp(-q@plus))-1/(1+np.exp(-q@minus))
                predictions[name][test[ok]]=np.rint(diff*10**8).astype(int)
                possible[name][test]=ok
        print("checked",kind,r+1,len(take),len(test),flush=True)
    check(max_error<1e-7,"parameter drift")
    rounded=0
    for name,val in predictions.items():
        gap=abs(roster_table[name+"_score"].to_numpy()-val)
        check(gap.max()<=1,"changed score")
        rounded+=int((gap!=0).sum())
        audit_rank(val,possible[name],roster_table,name)
    result=dict(source=kind,rows=len(ix),slots=len(roster_table),heads=heads,
                min_purge_minutes=int(observed.gap_min.min()),predictions=3*len(roster_table),
                alternate_rounding=rounded,parameter_tolerance=1e-7,
                direction_or_rank_errors=0,checked_training_labels=len(history))
    dump(result,output)
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]),Path(sys.argv[5]))
