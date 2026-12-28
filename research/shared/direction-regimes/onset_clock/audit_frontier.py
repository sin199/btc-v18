"""An independent enumeration: shortest subset for each target number of two-lag successes."""
from hashlib import sha256
from pathlib import Path
from itertools import product
import json
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def demand(x,info):
    if not x:
        raise ArithmeticError(info)


def curve(table):
    # To reach r at each delay, explicitly enumerate the possible numbers of shared wins.
    n = len(table)
    wins = table[["a","b"]].sum().to_numpy()
    shared = int((table.a & table.b).sum())
    target = np.arange(n+1)[:,None]
    common = np.arange(shared+1)[None,:]
    separate = np.maximum(0,target-common)
    eligible = ((separate<=wins[0]-shared)&(separate<=wins[1]-shared))
    size = np.where(eligible,common+separate*2,2*n+1).min(1)
    demand(np.all(np.diff(size)>=0),size)
    # The rest can be padded from unused calls.
    return np.searchsorted(size,np.arange(n+1),side="right")-1


def repairs(v,n):
    count = np.arange(n+1)
    prior = n-count
    ok = prior<len(v)
    success = np.zeros(len(count),bool)
    success[ok] = (v[prior[ok]]+count[ok])*10>=7*n
    return int(np.flatnonzero(success)[0])


def expected(data,min_side,n):
    p,up,dn = [curve(g) for g in (data,data[data.direction>0],data[data.direction<0])]
    def top(a,limit):
        index = np.arange(len(a))
        meet = index[(10*a>=index*7)&(index>=limit)]
        return int(meet.max()) if len(meet) else 0
    plus,minus = top(up,min_side),top(dn,min_side)
    counts = np.arange(len(p))
    pooling = p[counts>=n]/counts[counts>=n]
    l = np.arange(min_side,len(up))
    s = np.arange(min_side,len(dn))
    balanced = np.minimum.outer(up[l]/l,dn[s]/s)[np.add.outer(l,s)>=n]
    cost = min(repairs(up,k)+repairs(dn,n-k) for k in range(min_side,n+1-min_side))
    return dict(all_min_rate_upper=max(pooling,default=np.nan),both_side_min_rate_upper=max(balanced,default=np.nan),
                most_at_70=top(p,1),long_at_70=plus,short_at_70=minus,
                most_at_70_by_side=plus+minus if plus*minus else 0,
                hypothetical_new_both=repairs(p,n),hypothetical_new_both_by_side=cost)


def brute():
    checked = 0
    for a,b,c,d in product(range(9),repeat=4):
        n = a+b+c+d
        if n>8:
            continue
        g = pd.DataFrame([(1,1)]*a+[(1,0)]*b+[(0,1)]*c+[(0,0)]*d,columns=["a","b"],dtype=int)
        choice = np.array(list(product([0,1],repeat=n)),dtype=int)
        wins = (choice@g.to_numpy()).min(axis=1)
        best = np.zeros(n+1,int)
        np.maximum.at(best,choice.sum(axis=1),wins)
        np.testing.assert_array_equal(best,curve(g))
        checked += len(wins)
    return checked


def evidence(source,mode):
    profile = pd.read_csv(HERE/"locked/selected.csv")
    if mode=="bars":
        info = json.loads((HERE/"months.json").read_text())
        demand(sha256(source.read_bytes()).hexdigest()==info["hashes"]["perp.npy"],"revision")
        x = np.load(source,mmap_mode="r",allow_pickle=False)
        profile["flag"] = 0
    else:
        quotes = pd.read_csv(source/"quotes.csv.gz").set_index(["lag","t"])
        flags = pd.read_csv(source/"quality.csv.gz",index_col="t")
        profile["flag"] = flags.loc[profile.t,"flag"].values
    for k,sec in [("a",180),("b",360)]:
        if mode=="bars":
            index = ((profile.t.to_numpy()-1638316800000)//60000)+sec//60
            valid = (x[index,4]!=0)&(x[index+30,4]!=0)
            delta = x[index+30,0]-x[index,0]
        else:
            q = quotes.loc[sec].loc[profile.t]
            valid = (q.entry.ne(0)&q.end.ne(0)).values
            delta = q.end.values-q.entry.values
        profile[k] = np.where(valid,np.sign(delta)*profile.direction,0)
    return profile


def validate(mode,source,folder,dest):
    demand(mode in ["bars","trades"],mode)
    data = evidence(source,mode)
    bounds = pd.read_csv(folder/"capacity.csv")
    scores = pd.read_csv(HERE/"locked/states.csv.gz",usecols=["clock","window","t","score","reason"])
    calls = scores[scores.reason=="send"].set_index(["clock","t"])
    calibration = pd.read_csv(folder/"margin.csv")
    for r in bounds.itertuples():
        t = data[(data.clock==r.method)&(data.window==r.window)].copy()
        if r.case=="all_flags_correct":
            t.loc[t.flag==1,["a","b"]] = 1
        t[["a","b"]] = t[["a","b"]].eq(1)
        demand(len(t)==r.n and t.a.sum()==r.right_180 and t.b.sum()==r.right_360,r.method)
        n,limit = (600,100) if r.window=="primary" else (120,1)
        for col,v in expected(t,limit,n).items():
            np.testing.assert_allclose(getattr(r,col),v,atol=1e-12,rtol=0)
    for r in calibration.itertuples():
        t = data[(data.clock==r.method)&(data.window==r.window)].copy()
        if r.group!="all":
            t = t[t.direction==(1 if r.group=="long" else -1)]
        pred = calls.loc[r.method].loc[t.t,"score"].to_numpy()*t.direction.to_numpy()/1e8
        marks = t[["a","b"]].sum(1)
        successes = t[["a","b"]].eq(1).sum(1)
        mean = successes.mean()/2
        strict = (marks//2).where(marks.abs()==2,0).mean()
        demand(len(t)==r.n and (marks==2).sum()==r.both and (successes==0).sum()==r.neither and
               (marks==-2).sum()==r.both_strict_opposite and (pred>=.4).sum()==r.at_least_40,"margin group")
        np.testing.assert_allclose([r.right_average,r.observed_margin,r.observed_strict,
                                    r.forecast_margin,r.max_forecast,r.difference,r.implied_if_calibrated],
                                   [mean,2*mean-1,strict,pred.mean(),pred.max(),pred.mean()-strict,
                                    0.5+0.5*pred.mean()],atol=1e-12,rtol=0)
    report = dict(exhaustive_subsets=brute(),capacity_cells=len(bounds),margin_cells=len(calibration),
                  basis=mode,disagreements=0)
    with dest.open("x") as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write("\n")
    print(report)


if __name__=="__main__":
    validate(sys.argv[1],*map(Path,sys.argv[2:]))
