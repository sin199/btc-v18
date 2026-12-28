"""Independent integer review. Use original-side error flags from the scored ledger."""
from collections import Counter, defaultdict
from pathlib import Path
import sys
from ortools.sat.python import cp_model
from paired_impact.independent import read
from .design import check, dump


def prove(sample,tag,min_side,k,mode):
    # Sample rows: W sign followed by truth expressed relative to W (+1 for correct).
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
    engine = cp_model.CpSolver()
    engine.parameters.num_search_workers = 1
    engine.parameters.random_seed = 21450
    engine.parameters.linearization_level = 2
    verdict = engine.solve(model)
    if verdict==cp_model.INFEASIBLE:
        return None
    check(verdict==cp_model.OPTIMAL and engine.best_objective_bound==engine.objective_value,
          "incomplete independent bound")
    return int(engine.objective_value)


def relative(r):
    x,y = int(r["entry"]),int(r["end"])
    d = int(r["d"])
    final = (int(y>x)-int(y<x))*d if x and y else 0
    first = int(r["first_correct"]=="True")-int(r["first_opposite"]=="True")
    early = first if r["available_lead"]=="True" else 0
    check(d in (-1,1) and (final==1)==(r["right"]=="True") and
          (early==1)==(r["lead"]=="True"),"relative direction")
    return d,final,first,early


def selfcheck():
    from .test_joint import examples, enumerated
    count = 0
    for xs,m,k in examples():
        rows = [(a,*(a*z for z in b)) for a,*b in xs]
        for goal in ("end","touch","joint","advance"):
            checked = tuple(prove(rows,goal,m,k,mode)
                            for mode in ("fixed_max","free_max","min_changes"))
            check(checked==enumerated(xs,goal,m,k),"exhaustive comparison")
            count += 3
    return count


def run(results,ceilings,dest):
    data = defaultdict(dict)
    for r in read(results/"ledger.csv.gz"):
        if r["method"]=="W" and r["lag"] in ("180","360"):
            group = data[r["window"],r["clock"],r["t"]]
            check(r["lag"] not in group,"duplicate receipt")
            group[r["lag"]] = relative(r)
    split = defaultdict(list)
    for (w,c,_),pair in data.items():
        x,y = pair["180"],pair["360"]
        check(x[0]==y[0],"different delay signs")
        split[w,c].append((x[0],x[1],y[1],x[2],y[2],x[3],y[3]))
    keys = {(w,c,g) for w,c in split for g in ("end","touch","advance","joint")}
    solved = impossible = 0
    for row in read(ceilings):
        w,c,g = row["window"],row["clock"],row["goal"]
        keys.remove((w,c,g))
        rows = split[w,c]
        n,m,k = (651,100,600) if w=="primary" else (131,20,120)
        check(n==int(row["slots"])==len(rows) and m==int(row["side_min"]) and
              k==int(row["need"]),"per-side conditions")
        for metric in ("fixed_max","free_max","min_changes"):
            reference = prove(rows,g,m,k,metric)
            check(row[metric]==("" if reference is None else str(reference)),(w,c,g,metric))
            impossible += reference is None
            solved += 1
    check(not keys and solved==48 and len(data)==1564,"missing groups")
    report = dict(solver="CP-SAT",exhaustive_checks=selfcheck(),problems=solved,infeasible=impossible,optima=solved-impossible,
                  input_pairs=len(data),errors=0)
    dump(report,dest)
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
