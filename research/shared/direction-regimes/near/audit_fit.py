"""Refit with direct Newton updates and replay the alert state machine one event at a time."""
from bisect import bisect_right, bisect_left, insort
from collections import deque
from pathlib import Path
import sys
import json

import numpy as np
import pandas as pd
from scipy.special import expit

from near.archive import pinned, HERE, check

MS=60000
BEGIN=pd.Timestamp('2026-02-01T00:00Z').value//10**6
GAP=pd.Timestamp('2026-05-31T00:00Z').value//10**6
TEST=pd.Timestamp('2026-06-01T00:00Z').value//10**6
END=pd.Timestamp('2026-12-01T00:00Z').value//10**6


def refit(x,y):
    center=x.mean(0)
    sd=np.sqrt(np.mean((x-center)**2,axis=0))
    sd[sd==0]=1.
    z=np.column_stack([np.ones(len(x)),(x-center)/sd])
    penalty=np.diag([0.]+[100.]*x.shape[1])
    result=[]
    for target in y.T:
        w=np.zeros(z.shape[1])
        for _ in range(50):
            prob=expit(z@w)
            gradient=z.T@(prob-target)+penalty@w
            hessian=z.T@((prob*(1.-prob))[:,None]*z)+penalty
            step=np.linalg.solve(hessian,gradient)
            w-=step
            if np.linalg.norm(step)<1e-13:
                break
        else:
            raise ArithmeticError('no convergence')
        result.append(w)
    return np.array(result),sd


def verify_model(kind,d,spec):
    label=pd.read_csv(HERE/'inputs'/(kind+'_train.csv.gz')).set_index('t')
    use=(d.valid==1)&(d.t+37*MS<=GAP)
    check((d.loc[use,'t'].to_numpy()==label.index).all(),'label join')
    y=label[['up','down']].to_numpy()
    review={}
    for method in 'PCNY':
        fields=['move15','flow15','move1','flow1']
        if kind=='core':
            fields+=['G','gs']
        if method!='P':
            fields+=['i','di','loc']
        if method in 'NY':
            fields+=[('y_' if method=='Y' else '')+s for s in ['extra','dextra','tilt']]
        fit=spec[method]
        check(fit['columns']==fields and fit['rows']==len(y)
              and fit['last_label_close']<GAP and fit['train_start']>=BEGIN,'parameter scope')
        a=d[fields].to_numpy(float)
        w,sd=refit(a[use],y)
        raw=np.column_stack((fit['intercept'],fit['coef']))
        err=abs(w-raw).max()
        check(err<1.e-8,'refit')
        ready=d.quiet.eq(1).to_numpy()
        if method!='P':
            ready &= d.ok.to_numpy()==1
        if method=='Y':
            ready &= d.y_ok.to_numpy()==1
        score=(a/sd)@(w[0,1:]-w[1,1:])
        proj=np.rint(np.where(ready,score*1.e8,0.)).astype(np.int64)
        bypin=np.rint(np.where(ready,((a/sd)@(raw[0,1:]-raw[1,1:]))*1.e8,0.)).astype(np.int64)
        check((np.sign(proj)==np.sign(bypin)).all(),'refit sign')
        margin=abs(proj-bypin)
        check(margin.max()<=1, 're-fit precision')
        d[method+'_stored']=bypin
        d[method]=proj
        review[method]=dict(max_difference=float(err),max_rounded_gap=int(margin.max()),different_rounded_scores=int((bypin!=proj).sum()))
    return review


def legacy(d,save):
    diff=0
    for shift,name,record in [(0,'locked/calls.csv.gz','quality'),(15,'phase/locked/calls15.csv.gz','transfer')]:
        a=pd.read_csv(pinned(name)).set_index('t')
        if not shift:
            a=a[a.common==1]
        a=a[(a.index>=BEGIN)&(a.index+37*MS<=END)]
        b=d[d.t%(30*MS)==shift*MS].set_index('t')
        check(a.index.equals(b.index) and a.G.equals(b.G) and a.G_act.equals(b.G_act),'G clock')
        current=save[save.phase==shift].set_index('t')
        old=pd.read_csv(pinned('spot/'+record+'/locked/decisions.csv')).set_index('t')
        old=old[(old.index>=TEST)&(old.index+37*MS<=END)]
        check(current.index.equals(old.index),'old denominator')
        for k in ('G','A','B'):
            check(current[k].equals(old[k]),k)
        f=b.loc[current.index]
        for method in 'PCNY':
            check((np.sign(current[method])==np.sign(f[method])).all(),method)
            diff+=int((current[method]!=f[method]).sum())
        for method,key in [('two','valid'),('today','ok'),('clean','healthy')]:
            expect=np.where((f[key]==1)&(f.N!=0),np.sign(f.N),np.sign(f.G))
            check(np.array_equal(expect,current[method]),method)
    return {'rows':len(save),'integer_score_differences':diff}


class Pool:
    def __init__(self):
        self.past=deque()
        self.mag=[]

    def add(self,t,v):
        cutoff=t-30*1440*MS
        while self.past and self.past[0][0]<cutoff:
            _,a=self.past.popleft()
            idx=bisect_left(self.mag,a)
            check(self.mag.pop(idx)==a, 'rank consistency')
        if not v:
            return 0,0
        n,le=len(self.mag),bisect_right(self.mag,abs(v))
        insort(self.mag,abs(v))
        self.past.append((t,abs(v)))
        return n,le


def newclock(d,save):
    check(np.array_equal(d.t,np.arange(BEGIN+7*MS,END-37*MS+1,15*MS)),'test lattice')
    check(save.t.tolist()==d.loc[d.t>=TEST,'t'].tolist(),'denominator')
    state={k:Pool() for k in ('P','C','N','Y','P_all','healthy_N')}
    old={k:0 for k in ('P','C','N','Y','P_all','H')}
    actual={t.t:t for t in save.itertuples()}
    count=0
    delta=0
    for r in d.itertuples():
        metrics={k:state[k].add(r.t,getattr(r,k) if r.valid else 0) for k in 'PCNY'}
        metrics['P_all']=state['P_all'].add(r.t,r.P)
        metrics['healthy_N']=state['healthy_N'].add(r.t,r.N if r.healthy else 0)
        metrics['H']=metrics['healthy_N' if r.healthy else 'P_all']
        if r.t<TEST:
            continue
        row=actual[r.t]
        for k in 'PCNY':
            delta+=int(getattr(r,k)!=getattr(row,k))
            check(np.sign(getattr(r,k))==np.sign(getattr(row,k)),'sign')
        check(np.sign(row.H)==np.sign(r.N if r.healthy else r.P),'fallback')
        for k,(n,le) in metrics.items():
            check(n==getattr(row,k+'_n') and le==getattr(row,k+'_le'),('ranking',r.t,k,n,le))
            if k=='healthy_N':
                continue
            want=0
            if n>=400 and le*50>=49*n:
                want=-1 if r.t-old[k]<3600000 else 1
                if want==1:
                    old[k]=r.t
            check(getattr(row,k+'_act')==want,('cooldown',r.t,k))
            count+=1
    selected=save[save[[k+'_act' for k in old]].eq(1).any(axis=1)]
    pd.testing.assert_frame_equal(selected.reset_index(drop=True),pd.read_csv(HERE/'locked/selected.csv'))
    return dict(rows=len(save),action_checks=count,union=len(selected),integer_score_differences=delta)


def main(out):
    pars=json.loads((HERE/'locked/coefficients.json').read_text())
    report={}
    for kind in ('core','new'):
        d=pd.read_csv(HERE/'inputs'/(kind+'.csv.gz'),float_precision='round_trip')
        h=pd.read_csv(HERE/'health'/(kind+'.csv.gz'))
        check(np.array_equal(h.t,d.t) and np.array_equal(h.healthy,d.ok*(1-h.stale)*(1-h.outside)),
              'health')
        d['healthy']=h.healthy
        review=verify_model(kind,d,pars[kind])
        save=pd.read_csv(HERE/'locked'/(kind+'.csv.gz'))
        f=d.set_index('t').loc[save.t]
        for key in 'PCNY':
            check(np.array_equal(save[key],f[key+'_stored']),'projection under published coefficients')
        for k in ('prior_close','quiet','valid','ok','y_ok','healthy'):
            check(np.array_equal(save[k],f[k]),k)
        for k in ('move15','move1','direct'):
            expected=np.sign(f[k]).where(f.ok.eq(1) if k=='direct' else f.quiet.eq(1),0)
            check(np.array_equal(save[k],expected),k)
        report[kind]=dict(models=review,checks=(legacy if kind=='core' else newclock)(d,save))
    out.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
    print('fit and causal replay match',report['new']['checks'])


if __name__=='__main__':
    main(Path(sys.argv[1]))
