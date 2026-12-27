"""Independent counts using each possible split of conflicting labels between delays."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.files import require_files,check,dump
from ..train import OLD,ROOT,verify


def allowed(point,pre):
    a=point.entry
    b=point.end
    result=int(b>a)-int(b<a) if min(a,b)>0 else 0
    path=int(point.side) if a>0 and point.hit_sec>=0 else 0
    aligned=path if path*result==1 else 0
    strict=aligned if pre==-1 and point.hit_sec in range(300,1800) else 0
    return dict(end=result,first=path,joint=aligned,early=strict)


def allocate(b,x,y,c,n):
    # Try every way the conflicts can give credit to the fast or the slow lag.
    capacities=[min(x+k,y+c-k) for k in range(c+1)]
    table=[0]
    for selected in range(1,n+1):
        if selected<=b:
            table.append(selected)
        else:
            pairs=(selected-b)//2
            table.append(b+max(min(pairs,u) for u in capacities))
    return table


def original():
    a=pd.read_csv(OLD/'premium/arrival/grid.csv.gz')
    known=a[a.lag.isin([180,360])]
    states=pd.read_csv(OLD/'premium/first/results/states.csv.gz').query("model in ['H','P']")
    z=states[['model','window','t','lag','pre_sec']].merge(known,on=['t','lag'],validate='one_to_one')
    check(len(z)==len(states),'all pairs')
    return z


def audit(out):
    verify('BOUND_RESULTS','LOCK')
    require_files('ARRIVAL_GRID','FIRST_RESULTS')
    a=original()
    bounds=pd.read_csv(ROOT/'bounds/results/summary.csv').set_index(['window','panel','test'])
    frontier=pd.read_csv(ROOT/'bounds/results/retention.csv.gz').set_index(['window','panel','test'])
    total=0
    for (w,p),g in a.groupby(['window','model']):
        fast={}
        slow={}
        for row in g.itertuples():
            (fast if row.lag==180 else slow)[row.t]=allowed(row,row.pre_sec)
        check(fast.keys()==slow.keys(),'times')
        n=len(fast)
        for tag in ['first','joint','early','end']:
            cases=Counter()
            for t,left in fast.items():
                one=left[tag]
                other=slow[t][tag]
                if one and other:
                    kind='both' if one==other else 'conflict'
                elif one:
                    kind='fast_only'
                elif other:
                    kind='slow_only'
                else:
                    kind='neither'
                cases[kind]+=1
            key=(w,p,tag)
            s=bounds.loc[key]
            for item in ['both','conflict','fast_only','slow_only','neither']:
                check(cases[item]==s[item],'counts')
            trial=allocate(cases['both'],cases['fast_only'],cases['slow_only'],cases['conflict'],n)
            fixed=frontier.loc[key].sort_values('keep')
            keep=0
            required=[0]
            for k,r in enumerate(fixed.itertuples(),start=1):
                okay=10*trial[k]>=7*k
                if okay:
                    keep=k
                needed=next(i for i in range(k+1) if 10*(i+trial[k-i])>=7*k)
                check((k,trial[k],int(okay),needed)==(r.keep,r.highest,r.passes70,r.need_new),'retention')
                required.append(needed)
            m={'early':480,'primary':600,'recent':120}[w]
            check((trial[n],m,trial[m],keep,required[m],required[n])==
               (s.at_n,s.minimum,s.at_min,s.max_keep70,s.ideal_new_at_min,s.ideal_new_at_n),'groups')
            check(abs(s.rate_at_n-trial[n]/n)<1e-10 and abs(s.rate_at_min-trial[m]/m)<1e-10,'rates')
            total+=len(fixed)
    check(total==len(frontier)==4*2302 and len(bounds)==20,'full coverage')
    info=dict(pairs=len(a),profiles=len(bounds),tested_retention_counts=total)
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
