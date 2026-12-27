"""No model. Optimistic same-direction reachability on a fixed set of times."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..train import ROOT,verify
from premium.files import csv,check

MONTHS={'early':24,'primary':30,'recent':6}


def sides(z):
    op=z.entry.to_numpy()
    close=z.end.to_numpy()
    entered=op>0
    end=np.where(entered&(close>0),np.sign(close-op),0)
    first=np.where(entered&z.hit_sec.between(0,1799),z.first_side,0)
    joint=np.where(first==end,end,0)
    early=np.where((z.pre_sec<0)&(z.hit_sec>=300),joint,0)
    return {'end':end,'first':first,'joint':joint,'early':early}


def limit(b,x,y,c,m):
    """b double successes, x/y exclusive and c flexible one-sided successes."""
    return min(m,b+x+c,b+y+c,b+(x+y+c)//2,(m+b)//2)


def new_times(b,x,y,c,n,m):
    required=(7*m+9)//10
    # Even a perfect new time adds only one to each lag and to the intersection.
    return max(0,m-n,required-limit(b,x,y,c,n),2*required-m-b)


def analyze(a,d):
    b=int((a*d>0).sum())
    c=int((a*d<0).sum())
    x=int(((a!=0)&(d==0)).sum())
    y=int(((a==0)&(d!=0)).sum())
    z=int(((a==0)&(d==0)).sum())
    n=len(a)
    check(n==b+c+x+y+z,'pair classes')
    return b,x,y,c,z


def run(dest):
    verify('RESULTS','BOUND_SCOPE','BOUND_CODE')
    dest.mkdir()
    f=pd.read_csv(ROOT/'results/ledger.csv.gz').query("model=='O'")
    rows=[]
    levels=[]
    for (w,p),g in f.groupby(['window','panel']):
        fast,slow=[g[g.lag==d].sort_values('t') for d in (180,360)]
        check(np.array_equal(fast.t,slow.t) and fast.t.is_unique,'identical times')
        n=len(fast)
        m=20*MONTHS[w]
        check(m<=n,'target below original supply')
        a,d=sides(fast),sides(slow)
        for method in a:
            b,x,y,c,z=analyze(a[method],d[method])
            args=(b,x,y,c)
            best=limit(*args,n)
            at_m=limit(*args,m)
            edge=0
            for j in range(1,n+1):
                value=limit(*args,j)
                passing=10*value>=7*j
                if passing:
                    edge=j
                levels.append([w,p,method,j,value,int(passing),new_times(*args,n,j)])
            rows.append(dict(window=w,panel=p,test=method,n=n,months=MONTHS[w],both=b,fast_only=x,slow_only=y,
                    conflict=c,neither=z,fast=b+x+c,slow=b+y+c,at_n=best,rate_at_n=best/n,
                    minimum=m,need70=(7*m+9)//10,at_min=at_m,rate_at_min=at_m/m,
                    max_keep70=edge,ideal_new_at_min=new_times(*args,n,m),ideal_new_at_n=new_times(*args,n,n)))
    report=pd.DataFrame(rows)
    csv(report,dest/'summary.csv')
    csv(pd.DataFrame(levels,columns=['window','panel','test','keep','highest','passes70','need_new']),
        dest/'retention.csv.gz')
    print(report.query("window=='primary'").to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
