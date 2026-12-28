"""Hindsight limits only. Aggregate the labels first. Never output a list selected by outcome."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import milp, LinearConstraint
from ..base import save, check

KEY = ["window","method","target"]
LABELS = ["d","fast","slow"]


def counts(results):
    z = pd.read_csv(results/"ledger.csv.gz")
    z = z[z.method.isin(["S","O","F"])&z.lag.isin([180,360])].copy()
    z["initial"] = z.first_side
    z["advance"] = z.initial.where(~z.pre_move & z.hit_sec.between(300,1799),0)
    z["terminal"] = z.truth
    k = ["window","method","t","d"]
    pieces = []
    for col in ["terminal","initial","advance"]:
        x = z.pivot(index=k,columns="lag",values=col)
        check(x.isin([-1,0,1]).all().all(),"signed truth")
        x = x.rename(columns={180:"fast",360:"slow"}).reset_index().assign(target=col)
        pieces.append(x.groupby(KEY+LABELS).size().reset_index(name="n"))
    return pd.concat(pieces,ignore_index=True).sort_values(KEY+LABELS,ignore_index=True)


def solve(p,task,floor,side_min):
    # For each supplied triple, choose a nonnegative integer count published on each side.
    n = len(p)
    old = np.repeat(p.d.to_numpy(),2)
    order = np.tile([1,-1],n)
    flip = (order!=old).astype(int)
    entry = np.repeat(p[["fast","slow"]].to_numpy(),2,axis=0)
    success = (entry==order[:,None]).astype(int)
    bins = np.repeat(np.eye(n,dtype=int),2,axis=1)
    constraints = [LinearConstraint(bins,0,p.n.to_numpy())]
    total = np.ones(2*n,dtype=int)
    if task=="repair":
        constraints.append(LinearConstraint(total,floor,np.inf))
        objective = flip
    else:
        constraints.append(LinearConstraint(flip,0,0))
        objective = -total
    for d in ([0] if task=="overall" else [1,-1]):
        mask = total if d==0 else (order==d).astype(int)
        constraints.append(LinearConstraint(mask,1 if d==0 else side_min,np.inf))
        constraints.append(LinearConstraint((success.T*10-7)*mask,0,np.inf))
    result = milp(objective,integrality=1,constraints=constraints,options={"mip_rel_gap":0.0})
    if result.status==2:
        return None
    check(result.success and result.status==0 and result.mip_gap==0,"MILP unresolved")
    y = np.rint(result.x).astype(int)
    check((y>=0).all() and abs(result.fun-y@objective)<1e-6,"integrality")
    for rule in constraints:
        use = rule.A@y
        check((use>=rule.lb).all() and (use<=rule.ub).all(),"integer certificate")
    return y.reshape(-1,2)


def run(results,out):
    book = counts(results)
    cells,report = [],[]
    for key,g in book.groupby(KEY):
        name = dict(zip(KEY,key))
        months = 30 if key[0]=="primary" else 6
        floor,each = 20*months,20*months//6
        record = dict(**name,months=months,n=int(g.n.sum()),floor=floor,side_min=each)
        for task in ["overall","split","repair"]:
            solution = solve(g,task,floor,each)
            if solution is None:
                record[task] = None
                continue
            y = g.assign(task=task,long=solution[:,0],short=solution[:,1])
            cells.append(y)
            record[task] = int(np.where(y.d==1,y.short,y.long).sum()) if task=="repair" else int(solution.sum())
        report.append(record)
    stats = pd.DataFrame(report)
    for k in ("overall","split","repair"):
        stats[k] = stats[k].astype("Int64")
    out.mkdir(parents=True,exist_ok=False)
    save(book,out/"counts.csv")
    save(pd.concat(cells,ignore_index=True),out/"witness.csv")
    save(stats,out/"frontier.csv")
    print(stats.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
