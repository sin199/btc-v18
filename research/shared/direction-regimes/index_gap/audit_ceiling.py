"""CP-SAT proof using relative correctness instead of price signs."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
from ortools.sat.python import cp_model

from .base import HERE,check,verify,dump
from .audit_grade import rows


def prove(sample,tag,min_side,k,mode,relax=None):
    # Zero first-touch labels count as errors in either direction.
    # Count errors after keeping or reversing. Do not reuse the optimizer matrix.
    model = cp_model.CpModel()
    choices = []
    # Forget labels that no constraint uses. This reduces equivalent search branches.
    view = {"end":(0,1,2),"touch":(0,3,4),"joint":(0,1,2,3,4),"advance":(0,5,6)}[tag]
    types = Counter(tuple(x if i in view else 0 for i,x in enumerate(row)) for row in sample)
    for i,(key,n) in enumerate(types.items()):
        keep = model.new_int_var(0,n,"k"+str(i))
        flip = model.new_int_var(0,n if mode!="fixed_max" else 0,"f"+str(i))
        skip = model.new_int_var(0,n,"a"+str(i))
        model.add(keep+flip+skip==n)
        choices += [(key[0],key[1:],keep),(-key[0],tuple(-x for x in key[1:]),flip)]
    for side in (1,-1):
        subset = [(r,x) for d,r,x in choices if d==side]
        size = sum(x for _,x in subset)
        model.add(size>=min_side)
        if tag in ("end","joint"):
            for delay in (0,1):
                errors = sum(x for r,x in subset if r[delay]!=1)
                model.add(10*errors<=3*size)
    total = sum(x for _,_,x in choices)
    if tag in ("joint","touch","advance"):
        for idx in ((4,5) if tag=="advance" else (2,3)):
            errors = sum(x for _,r,x in choices if r[idx]!=1)
            model.add(10*errors<=3*total)
    if mode=="min_changes":
        model.add(total>=k)
        model.minimize(sum(x for _,_,x in choices[1::2]))
    else:
        model.maximize(total)
    if tag=="joint":
        # Dropping the end constraints gives the already proved touch optimum.
        # A witness attaining it certifies optimality. Infeasible relaxation
        # implies infeasibility of the stronger problem.
        if relax is None:
            return None
        model.clear_objective()
        model.add((sum(x for _,_,x in choices[1::2]) if mode=="min_changes" else total)==relax)
    engine = cp_model.CpSolver()
    engine.parameters.num_search_workers = 4
    engine.parameters.random_seed = 21450
    engine.parameters.linearization_level = 2
    verdict = engine.solve(model)
    if tag=="joint":
        check(verdict in (cp_model.OPTIMAL,cp_model.FEASIBLE),"joint witness absent")
        return relax
    if verdict==cp_model.INFEASIBLE:
        return None
    check(verdict==cp_model.OPTIMAL and engine.best_objective_bound==engine.objective_value,
          "incomplete independent bound")
    return int(engine.objective_value)


def run(dest):
    relaxations={}
    verify("CONTRASTS","RESULTS")
    observations=defaultdict(dict)
    for r in rows(HERE/"results/ledger.csv.gz"):
        if r["lag"] not in ("180","360"):
            continue
        d=int(r["d"])
        end=0 if r["flat"]=="1" or not d else 2*int(r["right"])-1
        pre=int(r["first"])-int(r["opposite"])
        observations[r["window"],r["method"]].setdefault(r["t"],{})[int(r["lag"])]=(
            d,end,pre,int(r["eligible"])*pre)
    count=feasible=0
    for row in rows(HERE/"limits.csv"):
        sample=[]
        for parts in observations[row["window"],row["method"]].values():
            a,b=parts[180],parts[360]
            check(a[0]==b[0] and a[0]!=0,"same signs")
            sample.append((a[0],a[1],b[1],a[2],b[2],a[3],b[3]))
        floor,k=(100,600) if row["window"]=="primary" else (20,120)
        check(int(row["side_min"])==floor and int(row["needed"])==k and int(row["n"])==len(sample),
              "denominator")
        for mode in ("fixed_max","free_max","min_changes"):
            key=row["window"],row["method"],mode
            bound=relaxations[key] if row["goal"]=="joint" else None
            value=prove(sample,row["goal"],floor,k,mode,bound)
            if row["goal"]=="touch":
                relaxations[key]=value
            check(row[mode]==("" if value is None else str(value)),(mode,row,value))
            feasible+=int(value is not None)
            count+=1
    check(count==120,"expected optimizations")
    outcome=dict(solver="CP-SAT",verified=count,optimal=feasible,infeasible=count-feasible,errors=0)
    dump(outcome,dest)
    print(outcome)


if __name__=="__main__":
    run(Path(sys.argv[1]))
