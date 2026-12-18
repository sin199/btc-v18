"""Recompute PD-05 via array windows, separate event discovery and Newton iterations."""
from pathlib import Path
import os
import argparse
import subprocess
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
import numpy as np
import pandas as pd
from scipy.special import expit
from numpy.lib.stride_tricks import sliding_window_view as win

ROOT = Path(__file__).resolve().parent
D,N = 288,105120


def read(f):
    return pd.read_csv(ROOT/f,float_precision='round_trip')


def events(b):
    c = b[:,4]
    last = {-1:0,1:0}
    for e in range(12,N):
        x = c[e-12]
        if abs(c[e]-x)<(.01-1e-12)*x:
            continue
        side = 1 if c[e]>x else -1
        gap = e-last[side]
        last[side] = e
        if gap<=12:
            continue
        first = next(t for t in range(e-11,e+1) if side*(c[t]-x)>=(.0025-1e-12)*x)
        good = []
        for j in range(e-12,min(first-2,N-12)):
            y = b[j+2,1]
            if side*(c[e]-c[j])>=(.0075-1e-12)*c[j] and side*(c[e]-y)>=(.005-1e-12)*y:
                good.append(j)
        yield e,side,first,good


def inputs(b):
    h,l,c,v = b[:,2:6].T
    r2 = np.diff(np.log(c))**2
    ready = np.r_[np.zeros(D,bool),win(v,289).min(1)>0]
    raw = []
    for n in (3,12,48,288):
        top = win(h,n).max(1)[1:]
        low = win(l,n).min(1)[1:]
        vol = win(v,n).sum(1)[1:]
        mean = np.divide(win((h+l+c)*v,n).sum(1)[1:],3*vol,out=np.zeros_like(vol),where=vol>0)
        for a,d in [(np.log(c[n:]/c[:-n]),np.sqrt(win(r2,n).sum(1))),
                    (2*c[n:]-top-low,top-low),(c[n:]-mean,top-low)]:
            raw.append(np.r_[np.zeros(n),np.divide(a,d,out=np.zeros_like(a),where=d>0)])
    for side in [1,-1]:
        shocks = np.r_[np.zeros(12,bool),side*(c[12:]-c[:-12])>=(.01-1e-12)*c[:-12]]
        valid = np.zeros(N,int)
        for n in range(1,11):
            extreme = win(c*side,n).max(1)
            a = c[:len(extreme)]
            valid[n-1:] += (~win(shocks,n).any(1)) & (extreme-side*a<(.0025-1e-12)*a)
        raw.append(valid)
    for n in [12,D]:
        raw.append(np.r_[np.zeros(n),np.sqrt(win(r2,n).sum(1))])
    raw.append(np.r_[np.zeros(D-1),win(v,12).mean(1)[D-12:]/win(v,D).mean(1)])
    return np.column_stack(raw),ready


def retrain(b,g,pool):
    X,ok = inputs(b)
    i = g.i.to_numpy()
    np.testing.assert_array_equal(g.ready,ok[i])
    np.testing.assert_array_equal(g[['up','down']],X[i,12:14])
    np.testing.assert_array_equal(g.decision_ms,b[i+1,0])
    np.testing.assert_array_equal(g.original,np.sign(b[i,4]-b[i-12,4]))
    worst = 0
    independent = g.copy()
    for day,part in g.groupby('fold'):
        stop = day*D
        tr = np.arange(stop-90*D,stop-12)
        tr = tr[ok[tr]]
        te = part.i.to_numpy()
        assert tr.max()+12<te.min() and te.max()<stop+30*D
        m = X[tr].mean(0)
        scale = np.sqrt(((X[tr]-m)**2).mean(0))
        z = lambda ids:np.column_stack([np.ones(len(ids)),np.clip((X[ids]-m)/np.where(scale==0,1,scale),-5,5)])
        A = z(tr)
        reg = np.diag([0.]+[.1]*17)
        for side,label in [(1,'up_logit'),(-1,'down_logit')]:
            weights = np.zeros(N)
            for e,s,_,slots in pool:
                if e>=stop or s!=side:
                    continue
                slots = [t for t in slots if stop-90*D<=t<stop-12 and ok[t]]
                if slots:
                    weights[slots] += 1/len(slots)
            w = weights[tr]
            y = (w>0).astype(float)
            w = .5*(w/w.sum()+(1-y)/(1-y).sum())
            beta = np.zeros(A.shape[1])
            for _ in range(30):
                p = expit(A@beta)
                grad = A.T@(w*(p-y))+reg@beta
                if max(abs(grad))<1e-12:
                    break
                hess = (A.T*(p*(1-p)*w))@A+reg
                beta -= np.linalg.solve(hess,grad)
            assert max(abs(grad))<1e-12
            estimate = z(te)@beta
            err = np.nanmax(abs(estimate-part[label].to_numpy()))
            assert err<1e-5,err
            independent.loc[part.index,label] = np.where(ok[te],estimate,np.nan)
            worst = max(err,worst)
    directions(independent)
    return worst


def directions(g):
    peak,side,pick = [],[],[]
    for r in g.itertuples():
        fallback = int(np.sign(r.up-r.down)) if r.up!=r.down else -r.original
        choices = {}
        if r.up and r.ready:
            choices[1] = r.up_logit
        if r.down and r.ready:
            choices[-1] = r.down_logit
        best = max(choices.values(),default=np.nan)
        chosen = [d for d,x in choices.items() if x==best]
        pred = (chosen[0] if len(chosen)==1 else fallback) if r.ready else 0
        gap = r.up_logit-r.down_logit
        peak.append(best)
        side.append(pred)
        pick.append(pred if best>0 and pred*gap>=np.log(2) else 0)
    np.testing.assert_array_equal(side,g.split)
    np.testing.assert_array_equal(pick,g.selective)
    return np.array(peak)


def schedule(g,rv,peak):
    chosen = []
    base = g.i.iloc[0]
    for day in range(125,365):
        left = day*D-base
        a = peak[left-30*D:left]
        sorted_scores = np.sort(a[np.isfinite(a)])
        cut = np.interp(.98*(len(sorted_scores)-1),np.arange(len(sorted_scores)),sorted_scores)
        n = 0
        for j in range(left,min(left+D,len(peak))):
            i = j+base
            if not peak[j]>=cut or not g.split.iat[j] or (chosen and i-chosen[-1]<7):
                continue
            if len(chosen)>=len(rv) or i<rv[len(chosen)]:
                continue
            chosen.append(i)
            n += 1
            if n==4:
                break
    return chosen


def pairing(events,start,times,reuse=False):
    allowed = set(times)
    records = []
    for e,s,f,slots in events:
        if e<start+12:
            continue
        choices = allowed.intersection(slots)
        if choices:
            i = min(choices)
            records.append([e,s,f,i])
            if not reuse:
                allowed.remove(i)
    return np.array(records)


def costs(b,issued,sides,stats):
    for r in stats.itertuples():
        side = sides[r.rule].to_numpy()
        keep = side!=0 if r.side==0 else side==r.side
        t,s = issued[keep],side[keep]
        x,y = b[t+1+r.delay//5,1],b[t+12,4]
        assert len(t)==r.n and (b[t+1+r.delay//5,5]>0).all() and (b[t+12,5]>0).all()
        z = y/x-1
        pnl = lambda f,l:((z*s*1e4)*(1+f*l/1e8)-(2+z)*(f+l)).mean()
        np.testing.assert_allclose([(s*z>0).mean(),pnl(0,0),pnl(5,2),pnl(10,5)],
                                   [r.accuracy,r.gross,r.net,r.stress],atol=1e-8,rtol=0)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and use a new destination')
    for name in ['INPUTS.sha256','PREDICTIONS.sha256','SHA256SUMS','TIMING.sha256','../pd03-clock/INPUTS.sha256']:
        path = (ROOT/name).resolve()
        subprocess.run(['sha256sum','--quiet','-c',path.name],cwd=path.parent,check=True)
    first = read('../w11-expansion/inputs/earlier.csv.gz')
    frames = {key:read(key+'.csv') for key in ['results/decisions','results/paired','results/costs',
        'timing/calls','timing/pairs','timing/costs','../pd03-clock/capped/calls']}
    rows = []
    for (venue,start),g in read('predictions/scores.csv.gz').groupby(['venue','start']):
        def use(key):
            t = frames[key]
            return t[(t.venue==venue)&(t.start==start)]
        if start=='2024-12-16':
            b = first[first.venue==venue][list('tohlcv')].to_numpy()
        else:
            file = 'binance.bin' if venue=='bn' else 'okx.bin'
            b = np.fromfile(ROOT/'../..'/file,dtype='<f8').reshape(N,-1)
        pool = list(events(b))
        err = retrain(b,g,pool)
        peak = directions(g)
        main_calls = use('results/decisions')
        t = main_calls.i.to_numpy()
        np.testing.assert_array_equal(t,use('../pd03-clock/capped/calls').i)
        costs(b,t,main_calls,use('results/costs'))
        for scope,idx in [('alerts',t),('shadow',g.loc[g.ready,'i'])]:
            a = use('results/paired')
            a = a[a.scope==scope]
            np.testing.assert_array_equal(pairing(pool,95*D,idx,scope=='shadow'),a[['e','side','first','i']])
        old = t[t>=125*D]
        new = schedule(g,old,peak)
        for clock,ids in [('old',old),('new',new)]:
            sends = use('timing/calls')
            sends = sends[sends.clock==clock]
            pairs = use('timing/pairs')
            pairs = pairs[pairs.clock==clock]
            np.testing.assert_array_equal(ids,sends.i)
            np.testing.assert_array_equal(pairing(pool,125*D,ids),pairs[['e','side','first','i']])
            stats = use('timing/costs')
            costs(b,sends.i.to_numpy(),sends,stats[stats.clock==clock])
        rows.append(dict(venue=venue,start=start,models=18,grid=len(g),max_error=err,fixed=len(t),new=len(new)))
    assert len(rows)==4
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    main(p.parse_args().out)
