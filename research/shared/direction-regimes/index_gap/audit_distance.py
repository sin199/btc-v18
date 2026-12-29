"""Dual formulation. Choose deletions from the full calendar and cap the remaining errors."""
from collections import Counter
from pathlib import Path
import sys

from ortools.sat.python import cp_model
from .base import HERE,OLD,verify,previous,check,dump
from .audit_grade import rows,compare


def solve(counts,threshold,k,level,criterion):
    model=cp_model.CpModel()
    cases=[]
    for j,((original,sign,wrong1,wrong2,wrong_first1,wrong_first2),available) in enumerate(counts.items()):
        excluded=model.new_int_var(0,available,"skip"+str(j))
        cases.append((original,sign,(wrong1,wrong2,wrong_first1,wrong_first2),available-excluded,excluded))
    for sign in (-1,1):
        side=[(errors,left) for _,s,errors,left,_ in cases if s==sign]
        n=sum(left for _,left in side)
        model.add(n>=threshold)
        for i in (0,1):
            model.add(10*sum(left for errors,left in side if errors[i])<=3*n)
    size=sum(left for _,_,_,left,_ in cases)
    if level!="end":
        for i in (2,3):
            model.add(10*sum(left for _,_,errors,left,_ in cases if errors[i])<=3*size)
    omit=sum(e for _,_,_,_,e in cases)
    add=sum(left for x,_,_,left,_ in cases if not x)
    drop=sum(e for x,_,_,_,e in cases if x)
    if criterion!="max_calls":
        model.add(size>=k)
    model.minimize(dict(max_calls=omit,min_add=add,min_drop=drop,min_churn=add+drop)[criterion])
    engine=cp_model.CpSolver()
    engine.parameters.num_search_workers=4
    engine.parameters.linearization_level=2
    verdict=engine.solve(model)
    if verdict==cp_model.INFEASIBLE:
        return None
    check(verdict==cp_model.OPTIMAL and engine.best_objective_bound==engine.objective_value,"unproved answer")
    val=int(engine.objective_value)
    return sum(counts.values())-val if criterion=="max_calls" else val


def setup(times,quotes,gate,mode):
    data=Counter()
    for t,r in times.items():
        side=int(r["old"])
        original=int(r[gate+"_sent"])!=0
        err=[]
        misses=[]
        for lag in ("180","360"):
            p=quotes[t,lag]
            err.append((int(p["end"])-int(p["entry"]))*side<=0)
            invalid=(int(p["pre_sec"])>=0 or not 300<=int(p["hit_sec"])<1800)
            misses.append(mode!="end" and (int(p["first_side"])!=side or (mode=="early" and invalid)))
        data[original,side,*err,*misses]+=1
    return data


def check_gap(row,counts,k):
    total=sum(counts.values())
    required=next(n for n in range(k+1) if n*10>=k*7)
    def hits(index,active):
        return sum(n for item,n in counts.items() if not item[index] and (item[0] or not active))
    p1,p2=hits(4,False),hits(5,False)
    a,b=hits(4,True),hits(5,True)
    c=sum(n for item,n in counts.items() if not item[0] and not item[4] and not item[5])
    x=max(required-a,0)
    y=max(required-b,0)
    need=min(x,y,c)
    extra=need+(x-need)+(y-need)
    compare(row,dict(need_each=required,pool2=p1,pool5=p2,kept2=a,kept5=b,gap2=x,gap5=y,
                     double_outside=c,addition_floor=extra,upper_one_lag=(10*min(p1,p2))//7,
                     enough=p1>=required and p2>=required,pool=total),"simple check")


def run(folder,dest):
    verify("TIMING_LOCK","TIMING_CHECKS","DISTANCE_DESIGN")
    previous("market/quotes.csv.gz")
    locked=list(rows(HERE/"timing-lock.csv"))
    q={(v["t"],v["lag"]):v for v in rows(OLD/"market/quotes.csv.gz") if v["lag"] in ("180","360")}
    def entries(name):
        parsed=list(rows(folder/name))
        key={(r["window"],r["from_gate"],r["goal"]):r for r in parsed}
        check(len(key)==len(parsed),"duplicate bound")
        return key
    joint=entries("distance.csv")
    simple=entries("necessary.csv")
    opt=impossible=0
    for w,low,k in (("primary",100,600),("recent",20,120)):
        times={v["t"]:v for v in locked if v["window"]==w}
        for g in ("O","F","Z"):
            for mode in ("joint","early","end"):
                key=(w,g,mode)
                r=joint.pop(key)
                counter=setup(times,q,g,mode)
                current=sum(n for item,n in counter.items() if item[0])
                base=dict(current=current,side_min=low,needed=k,pool=len(times))
                if mode!="end":
                    note=simple.pop(key)
                    compare(note,base,"inputs")
                    check_gap(note,counter,k)
                for target in ("max_calls","min_add","min_drop","min_churn"):
                    x=solve(counter,low,k,mode,target)
                    check(r[target]==("" if x is None else str(x)),(key,target,r[target],x))
                    opt+=int(x is not None)
                    impossible+=int(x is None)
                compare(r,dict(**base,possible=x is not None),"volume and feasibility")
    check(not joint and not simple and opt+impossible==72,"objective count")
    info=dict(problems=72,optimal=opt,infeasible=impossible,scalar_checks=12,errors=0)
    dump(info,dest)
    print(info)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
