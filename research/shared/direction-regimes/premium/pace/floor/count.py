"""Necessary changes to existing directions. Outcomes are known, no decision list is exported."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from ...files import HERE, check, csv, require_files

NAMES=['H','K_R','K_P','U_R','U_P','P','F','R']


def pair(rows):
    k=rows[rows.lag==180].sort_values('t').reset_index(drop=True)
    q=rows[rows.lag==360].sort_values('t').reset_index(drop=True)
    check(k.t.is_unique and k[['t','direction','origin']].equals(q[['t','direction','origin']]),
          'different lists')
    check(k.direction.abs().eq(1).all() and (k.t.diff().dropna()>=3600000).all(),'schedule')
    def answer(a):
        y=np.where((a.entry>0)&(a.end>0),np.sign(a.end-a.entry),0)
        check(np.array_equal(a.direction*y>0,a.right),'original grade')
        return y
    return list(zip(k.origin.ne('extra'),k.direction,answer(k),answer(q),strict=True))


def credit(group,s):
    held,d,x,y=group
    v=[1,int(s==x),int(s==y)]
    return np.array(v+[0]*3 if s==1 else [0]*3+v,dtype=np.int64)


def lower(old,fast,slow,minimum):
    return max(0,minimum-old,(7*old-10*min(fast,slow)+2)//3)


def direct(pairs,minimum=600):
    held=[r for r in pairs if r[0]]
    extra=[r for r in pairs if not r[0]]
    n=len(pairs)
    f=sum(int(s==x) for _,s,x,y in held)
    b=sum(int(s==y) for _,s,x,y in held)
    a=f+sum(int(x!=0) for _,s,x,y in extra)
    c=b+sum(int(y!=0) for _,s,x,y in extra)
    tradeoffs=sum(int(x*y<0) for _,s,x,y in extra)
    # Assign each opposite pair to one lag. Each non-opposite pair has one non-dominated sign.
    common=min(a,c,(a+c-tradeoffs)//2)
    goal=(7*n+9)//10
    return dict(n=n,retained=len(held),old_fast=f,old_slow=b,extras=len(extra),
                would_need_perfect=lower(len(held),f,b,minimum),
                needed_at_n=goal,fast_ceiling=a,slow_ceiling=c,conflicting=tradeoffs,
                weaker_ceiling=common,weaker_rate=common/n,necessary_revisions=max(0,goal-common))


def integer(pairs,mode,min_side=100):
    # One bounded integer per group denotes the number of reversed signs.
    # Credit order is count, fast and slow for long, then the three for short.
    groups=Counter(pairs)
    keys=list(groups)
    cap=np.array([groups[g] for g in keys])
    baseline=np.stack([credit(g,g[1]) for g in keys]).T
    delta=np.stack([credit(g,-g[1]) for g in keys]).T-baseline
    held=np.array([int(g[0]) for g in keys])
    base=baseline@cap
    if mode=='ceiling':
        # With inherited directions fixed, maximize the lower of the two hit counts.
        upper=np.r_[cap*(1-held),len(pairs)]
        cost=np.r_[np.zeros_like(cap),-1]
        A=np.stack([np.r_[delta[k]+delta[k+3],-1] for k in [1,2]])
        target=np.array([-base[k]-base[k+3] for k in [1,2]])
    elif mode=='total':
        upper=cap
        cost=held
        A=np.stack([delta[k]+delta[k+3] for k in [1,2]])
        target=np.array([(7*len(pairs)+9)//10-base[k]-base[k+3] for k in [1,2]])
    elif mode=='side':
        upper=cap
        cost=held
        source=np.eye(6,dtype=np.int64)
        mapping=np.stack([source[k] for k in [0,3]]+
                         [10*source[k+j]-7*source[k] for k in [0,3] for j in [1,2]])
        A=mapping@delta
        target=np.array([min_side,min_side,0,0,0,0])-mapping@base
    else:
        raise ValueError('unknown problem')
    z=milp(cost,integrality=1,bounds=Bounds(0,upper),constraints=LinearConstraint(A,target,np.inf),
           options={'mip_rel_gap':0})
    if z.status==2:
        return None
    check(z.success and z.mip_gap==0.,'no optimality certificate')
    v=np.rint(z.x).astype(np.int64)
    check(np.all((0<=v)&(v<=upper)) and np.all(A@v>=target),'noninteger witness')
    check(abs(float(cost@v)-z.fun)<1e-7,'objective')
    # Independent reconstruction checks denominators and eligibility after the flips.
    totals=Counter()
    for g,num,flip in zip(keys,cap,v[:len(keys)],strict=True):
        fixed,s,x,y=g
        for d,k in [(s,num-flip),(-s,flip)]:
            totals[d,'n']+=k
            totals[d,180]+=k*int(d==x)
            totals[d,360]+=k*int(d==y)
    if mode=='ceiling':
        check(min(totals[1,d]+totals[-1,d] for d in [180,360])==v[-1],'attained hits')
        return int(v[-1])
    if mode=='side':
        check(all(totals[s,'n']>=min_side and 10*totals[s,d]>=7*totals[s,'n']
                  for s in [-1,1] for d in [180,360]),'per-direction target')
    check(all(10*(totals[1,d]+totals[-1,d])>=7*len(pairs) for d in [180,360]),'pooled target')
    return int(cost@v)


def run(out):
    require_files('FLOOR_SCOPE','RESULTS','PACE_RESULTS')
    out.mkdir()
    frames=[pd.read_csv(p/'results/ledger.csv.gz') for p in (HERE,HERE/'pace')]
    primary=pd.concat(frames,ignore_index=True).query("window=='primary'")
    result=[]
    counts=[]
    for name in NAMES:
        pairs=pair(primary[primary.model==name])
        check(len(pairs)>=600,'under minimum')
        diag=direct(pairs)
        goal=integer(pairs,'ceiling')
        check(goal==diag['weaker_ceiling'],'ceiling disagrees')
        a=integer(pairs,'total')
        b=integer(pairs,'side')
        check((a is None and b is None) or (a is not None and a>=diag['necessary_revisions']
                                             and (b is None or b>=a)),'correction order')
        result.append(dict(model=name,**diag,total_min_changes=a,side_min_changes=b))
        for (fixed,sign,x,y),num in sorted(Counter(pairs).items()):
            counts.append(dict(model=name,original=int(fixed),direction=sign,fast=x,slow=y,n=num))
    table=pd.DataFrame(result)
    csv(table,out/'minimum.csv')
    csv(pd.DataFrame(counts),out/'counts.csv')
    print(table.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
