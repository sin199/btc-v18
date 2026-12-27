"""Lock causal scores and separate timers for every policy, with no test outcomes."""
from bisect import bisect_left, bisect_right, insort
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .files import HERE, PARENT, WINDOWS, EDGES, DAY, MIN, check, require_files, dump, csv
from .features import PRICE, EXTRA
from near.price.predict import fit
from near.predict import project, protect

TRACKS={'P':'P','R':'D','M':'C','L':'L'}
POLICIES=['P','R','V','M','L']


def rank(t,score,start):
    """Count [T-30d,T) references. An equal earlier score counts as less or equal."""
    check(len(t)==len(score) and (np.diff(t)>0).all(),'history')
    pool=[]
    left=0
    n=np.zeros(len(t),dtype=np.int32)
    le=n.copy()
    x=abs(score)
    for i,v in enumerate(x):
        while t[left]<t[i]-30*DAY:
            if x[left]:
                j=bisect_left(pool,x[left])
                check(j<len(pool) and pool[j]==x[left],'aging')
                pool.pop(j)
            left+=1
        if v:
            if t[i]>=start:
                n[i],le[i]=len(pool),bisect_right(pool,v)
            insort(pool,v)
    return n,le


def passing(n,le):
    return (n>=400)&(50*le>=49*n)


def run_timer(t,eligible):
    check(len(t)==len(eligible) and (np.diff(t)>0).all(),'unordered timer')
    act=np.zeros(len(t),dtype='int8')
    prior=np.zeros(len(t),dtype='int64')
    last=None
    for i in np.flatnonzero(eligible):
        if last is not None and t[i]-last<60*MIN:
            act[i]=-1
            prior[i]=last
        else:
            act[i]=1
            last=t[i]
    return act,prior


def block(rows,labels,start,stop):
    train=labels[labels.block==start].merge(rows,on='t',how='left',validate='1:1')
    check(((train.quiet==1)&(train.before==1)).all(),'invalid labels')
    used=train.dropna(subset=EXTRA)
    models=dict(P=fit(train,PRICE,start), C=fit(used,PRICE,start), D=fit(used,PRICE+EXTRA,start))
    ref=rows[(rows.t>=start-30*DAY)&(rows.t<stop)].reset_index(drop=True).copy()
    qualified=(ref.quiet==1)&(ref.before==1)
    ref['block']=start
    ref['ready']=ref.b.notna().astype('int8')
    ref['stale_ready']=ref.late_b.notna().astype('int8')
    ref['P']=np.where(qualified,project(ref,models['P']),0)
    for key in ('C','D','L'):
        stale=key=='L'
        model=models['D' if stale else key]
        data=ref
        if stale:
            data=ref.copy()
            data[EXTRA]=data[['late_'+x for x in EXTRA]].to_numpy()
        available=data.b.notna()
        ref[key]=np.where(qualified&available,project(data,model),ref.P)
    t=ref.t.to_numpy()
    for key in TRACKS.values():
        ref[key+'_n'],ref[key+'_le']=rank(t,ref[key].to_numpy(),start)
    for key in ('move15','move1','b'):
        ref[key]=np.sign(ref[key].fillna(0)).astype(int)
    fields=['t','block','prior_close','quiet','before','ready','stale_ready','move15','move1','b']
    for key in TRACKS.values():
        fields.extend([key,key+'_n',key+'_le'])
    return ref.loc[ref.t>=start,fields].copy(),models


def timers(f):
    t=f.t.to_numpy()
    masks={name:passing(f[k+'_n'].to_numpy(),f[k+'_le'].to_numpy()) for name,k in TRACKS.items()}
    masks['V']=masks['P']&(np.sign(f.P.to_numpy())==np.sign(f.D.to_numpy()))
    for key,mask in masks.items():
        f[key+'_act'],f[key+'_blocked_by']=run_timer(t,mask)
    return f


def match_previous(a):
    protect('PRICE_LOCK')
    old=pd.read_csv(PARENT/'near/price/locked/actions.csv.gz')
    rel={'t':'t','prior_close':'prior_close','P':'P','P_n':'hist','P_le':'le_count','P_act':'P_act',
         'block':'block','move15':'move15','move1':'move1'}
    for k,v in rel.items():
        check(np.array_equal(a[k].to_numpy(),old[v].to_numpy()),'P reproduction failed '+k)


def freeze(out):
    require_files('PLAN','SOURCE','INPUT','ENGINE')
    out.mkdir()
    rows=pd.read_csv(HERE/'inputs/rows.csv.gz',float_precision='round_trip')
    label=pd.read_csv(HERE/'inputs/labels.csv.gz')
    check(label.t.is_unique and rows.t.is_unique,'duplicate anchors')
    params={}
    frames=[]
    for name,(left,right) in WINDOWS.items():
        batches=[]
        for start,end in zip(EDGES[:-1],EDGES[1:],strict=True):
            if left<=start<right:
                stop=end if end<right else end-37*MIN+1
                q,w=block(rows,label,start,stop)
                params[str(start)]=w
                batches.append(q)
        f=timers(pd.concat(batches,ignore_index=True))
        f.insert(0,'window',name)
        if name=='primary':
            match_previous(f)
        check(np.array_equal(f.t,np.arange(left+7*MIN,right-37*MIN+1,15*MIN)),name+' coverage')
        frames.append(f)
        print(name,len(f),'eligible',int(sum((f.before*f.quiet)>0)),
              'actions',[(k,int(sum(f[k+'_act']==1)),int(sum(f[k+'_act']==-1))) for k in POLICIES])
    table=pd.concat(frames,ignore_index=True)
    chosen=table[(table[[key+'_act' for key in POLICIES]]==1).any(axis=1)].copy()
    check(chosen.t.is_unique and len(params)==10,'selection')
    csv(table,out/'actions.csv.gz')
    csv(chosen,out/'selected.csv')
    dump(params,out/'weights.json')
    print('union anchors',len(chosen))


if __name__=='__main__':
    freeze(Path(sys.argv[1]))
