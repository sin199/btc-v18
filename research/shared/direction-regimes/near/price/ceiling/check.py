"""Second calculation using only frozen sign lists and unscored public price pairs."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from near.archive import check

ROOT=Path(__file__).resolve().parents[1]


def guaranteed(k,counts):
    """Best lesser hit count across two lags in the same subset of size k."""
    _,fast,slow,both=counts.T
    # Keep the both-hit items first. Fill the rest balancing the single-lag items.
    return np.minimum(np.minimum(fast,slow),np.minimum(k,(k+both)//2))


def largest(counts):
    n,x,y,a=counts.T
    size=np.minimum(n,np.minimum(10*np.minimum(x,y)//7,5*a//2))
    while True:
        bad=10*guaranteed(size,counts)<7*size
        if not bad.any():
            break
        size[bad]-=1
    return size


def score(vector,signs):
    a,b=vector
    return np.array([1,int(a==signs),int(b==signs),int(a==b==signs)],int)


def contribution(vector,side):
    hit=score(vector,side)
    empty=np.zeros(4,int)
    return np.r_[hit,empty] if side==1 else np.r_[empty,hit]


def enumeration(z,method):
    # Original P and J share a clock. Each Q-only stamp creates an include/exclude branch.
    # On including one, remove every conflicting P/J time. Removing more is always allowed.
    if method=='Q':
        common=z[z.Q_act==1]
        extras=z.iloc[:0]
    else:
        common=z[z.P_act==1]
        extras=z[z.P_act!=1] if method=='PJQ' else z.iloc[:0]
    check((np.diff(common.t)>=3600000).all() and (np.diff(extras.t)>=3600000).all(),'invalid original gap')
    for bitmask in range(1<<len(extras)):
        enabled=[j for j in range(len(extras)) if bitmask>>j&1]
        added=extras.iloc[enabled]
        keep=np.ones(len(common),bool)
        for t in added.t:
            keep&=abs(common.t.to_numpy()-t)>=3600000
        avail=pd.concat([common[keep],added])
        initial=np.zeros(8,int)
        delta=[]
        for r in avail.itertuples():
            s=r.renew if method=='J' else int(np.sign(r.P))
            v=contribution((r.fast,r.slow),s)
            initial+=v
            if method=='PJQ' and r.P_act==1 and r.renew!=s:
                delta.append(contribution((r.fast,r.slow),r.renew)-v)
        rows=initial[None,:]
        for d in delta:
            rows=np.concatenate([rows,rows+d])
        yield rows


def exhaustive(z,method):
    answers=[0,0,0]
    tested=0
    for stats in enumeration(z,method):
        tested+=len(stats)
        left,right=stats[:,:4],stats[:,4:]
        total=left+right
        feasible=total[:,0]>=600
        if feasible.any():
            answers[0]=max(answers[0],int(guaranteed(600,total[feasible]).max()))
        answers[1]=max(answers[1],int(largest(total).max()))
        l,r=largest(left),largest(right)
        ok=(l>=100)&(r>=100)
        if ok.any():
            answers[2]=max(answers[2],int((l+r)[ok].max()))
    return answers,tested


def run(table,out):
    z=pd.read_csv(ROOT/'locked/selected.csv')
    q=pd.read_csv(ROOT/'market/quotes.csv.gz').set_index(['lag','t'])
    for name,d in [('fast',180),('slow',360)]:
        a=q.loc[d].loc[z.t]
        check((a.entry>0).all() and (a.end>0).all(),'missing reference')
        z[name]=np.sign(a.end.to_numpy()-a.entry.to_numpy())
    check((z.loc[z.Q_act==1,'renew']==np.sign(z.loc[z.Q_act==1,'P'])).all(),'shared sign')
    results={}
    records=pd.read_csv(table)
    check(records.method.tolist()==['P','J','Q','PJQ'],'hypotheses')
    for row in records.itertuples():
        answer,n=exhaustive(z,row.method)
        check(answer==[row.possible,row.pooled,row.per_side],(row.method,answer))
        check(row.required-row.possible==row.shortfall and row.fixed_n==600 and
              abs(row.rate*600-row.possible)<1.e-9,'target')
        results[row.method]=dict(combinations=n,at_600=answer[0],pooled_limit=answer[1],side_limit=answer[2])
    out.write_text(json.dumps(results,indent=2,sort_keys=True)+'\n')
    print(results)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
