"""Independent PD-04 and PD-04B reconstruction, no model or evaluator imports."""
import argparse
import os
from pathlib import Path
import subprocess
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view as windows

HERE = Path(__file__).resolve().parent
D = 288


def read(f):
    return pd.read_csv(HERE/f,float_precision='round_trip')


def refit(b,g):
    hi,lo,c,v = b[:,2:6].T
    lc = np.log(c)
    typ = (hi+lo+c)/3
    variables = []
    for h in (3,12,48,288):
        top = windows(hi,h).max(axis=1)[1:]
        low = windows(lo,h).min(axis=1)[1:]
        rr = np.sqrt(windows(np.diff(lc)**2,h).sum(1))
        volume = windows(v,h).sum(1)[1:]
        mean = np.divide(windows(typ*v,h).sum(1)[1:],volume,out=np.zeros_like(top),where=volume>0)
        for a,d in [(lc[h:]-lc[:-h],rr),(2*c[h:]-(top+low),top-low),(c[h:]-mean,top-low)]:
            variables.append(np.r_[np.zeros(h),np.divide(a,d,out=np.zeros_like(a),where=d>0)])
    X = np.stack(variables,axis=1)
    ready = np.r_[np.zeros(D,bool),windows(v,D+1).min(1)>0]
    error = []
    for fold,part in g.groupby('fold'):
        tr = np.arange((fold-90)*D,fold*D)
        tr = tr[tr+12<fold*D]
        tr = tr[ready[tr]&(v[tr+2]>0)&(v[tr+12]>0)]
        ix = part.i.to_numpy()
        assert tr.max()+12<ix.min() and ix.max()<(fold+30)*D and ready[ix].all()
        scale = np.linalg.norm(X[tr],axis=0)/np.sqrt(len(tr))
        def z(idx):
            return np.clip(X[idx]/np.where(scale>0,scale,1),-5,5)
        y = np.sign(c[tr+12]-b[tr+2,1])
        # Direct least squares on the augmented system, without normal equations.
        aug = np.vstack([z(tr),np.eye(12)*np.sqrt(.1*len(tr))])
        beta = np.linalg.lstsq(aug,np.r_[y,np.zeros(12)],rcond=None)[0]
        pred = z(ix)@beta
        error.extend(abs(pred-part.score))
        np.testing.assert_array_equal(np.sign(pred),part.ridge)
    assert len(error)==len(g) and max(error)<1e-8
    return max(error)


def universe(b):
    c = b[:,4]
    previous = {-1:0,1:0}
    for e in range(12,len(b)):
        ref = c[e-12]
        s = 1 if c[e]>ref else -1
        if abs(c[e]-ref)<(.01-1e-12)*ref:
            continue
        ok = e-previous[s]>12 and e>=95*D+12
        previous[s] = e
        if ok:
            first = next(i for i in range(e-11,e+1) if s*(c[i]-ref)>=(.0025-1e-12)*ref)
            yield e,s,first


def pairing(b,events,times,sides,stored):
    sent = dict(zip(times,sides))
    matches = []
    for e,s,first in events:
        slot = np.nan
        for j in range(e-12,min(first,e-1)):
            if sent.get(j)!=s:
                continue
            x = b[j+2,1]
            if s*(b[e,4]-b[j,4])>=(.0075-1e-12)*b[j,4] and s*(b[e,4]-x)>=(.005-1e-12)*x:
                slot = j
                del sent[j]
                break
        matches.append((e,s,first,slot,(first-slot)*300))
    np.testing.assert_equal(np.array(matches),stored[['e','side','first','i','lead_s']].to_numpy())


def path(b,i,s):
    rows = b[i+2:i+13]
    if rows[:,5].min()<=0:
        return 'missing'
    x = rows[0,1]
    a = np.flatnonzero(np.r_[rows[:,2]-x>=(.002-1e-12)*x,True])[0]
    d = np.flatnonzero(np.r_[x-rows[:,3]>=(.002-1e-12)*x,True])[0]
    if a==d:
        return 'neither' if a==11 else 'both'
    return 'right' if (a<d)==(s>0) else 'wrong'


def payouts(b,book,i,j,s,main):
    np.testing.assert_array_equal(i,book.i)
    np.testing.assert_array_equal(s,book.side)
    x,y = b[j,1],b[i+12,4]
    if not main:
        np.testing.assert_array_equal(x,book.entry)
        np.testing.assert_array_equal(y,book.exit)
        np.testing.assert_array_equal(b[j-1,0],book.issued_ms)
        np.testing.assert_array_equal(j-2,book.issued)
    assert np.all(b[j,5]>0) and np.all(b[i+12,5]>0)
    np.testing.assert_array_equal((y-x)*s>0,book.correct)
    for f,l,column in [(0,0,'gross'),(5,2,'net'),(10,5,'stress')]:
        calc = (y/x-1)*s*1e4*(1+f*l/1e8)-(y/x+1)*(f+l)
        np.testing.assert_allclose(calc,book['bp'+str(f+l) if main else column],atol=1e-9,rtol=0)


def intervals(seed,book,tests,candidate,control):
    days = book.pivot(index='i',columns='rule',values='correct')
    idx = np.random.default_rng(seed).integers(0,270,(10000,39))
    counts = np.zeros((10000,270),dtype=np.int16)
    for k in range(270):
        np.add.at(counts,(np.arange(len(idx)),(idx[:,k//7]+k%7)%270),1)
    w = counts[:,days.index.to_numpy()//D-95]
    assert len(tests)==2 and w.sum(1).min()>0
    for r in tests.itertuples():
        d = days[candidate]-(.5 if r.control=='chance' else days[control])
        draws = (w*d.to_numpy()).sum(1)/w.sum(1)
        np.testing.assert_allclose([d.mean(),*np.percentile(draws,[.3125,99.6875])],
                                   [r.delta,r.lo,r.hi],atol=1e-12)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Keep assertions and choose a new file')
    for folder,file in [(HERE,'SHA256SUMS'),(HERE,'FOLLOW.sha256'),(HERE,'INPUTS.sha256'),
                        (HERE.parent/'pd03-clock','INPUTS.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',file],cwd=folder,check=True)
    old = read('../w11-expansion/inputs/earlier.csv.gz')
    tables = {name:read(name+'.csv') for name in ['results/ledger','results/events','results/paired',
        'follow/ledger','follow/events','follow/tests','../pd03-clock/capped/calls']}
    rows = []
    for (venue,start),g in read('results/signals.csv').groupby(['venue','start']):
        def group(name):
            a = tables[name]
            return a[(a.venue==venue)&(a.start==start)]
        if start=='2024-12-16':
            b = old[old.venue==venue][list('tohlcv')].to_numpy()
        else:
            file = 'binance.bin' if venue=='bn' else 'okx.bin'
            b = np.fromfile(HERE/'../..'/file,dtype='<f8').reshape(365*D,-1)
        i = g.i.to_numpy()
        np.testing.assert_array_equal(group('../pd03-clock/capped/calls').i,i)
        np.testing.assert_array_equal(g.decision_ms,b[i+1,0])
        o = np.sign(b[i,4]-b[i-12,4])
        np.testing.assert_array_equal(g.original,o)
        err = refit(b,g)
        r = g.ridge.to_numpy()
        follow = np.sign(b[i+1,4]-b[i,4])
        side = dict(original=o,ridge=r,long=np.ones_like(r),short=-np.ones_like(r),reverse=-o,
                    stale=o,late_ridge=r,late_reverse=-o,response=np.where(follow==0,o,follow))
        events = list(universe(b))
        for folder in ['results','follow']:
            book,stored = group(folder+'/ledger'),group(folder+'/events')
            for rule,part in book.groupby('rule'):
                s = side[rule]
                shift = int(rule in ['stale','late_ridge','late_reverse','response'])
                pairing(b,events,i+shift,s,stored[stored.rule==rule])
                if folder=='results':
                    for lag,x in part.groupby('delay_min'):
                        payouts(b,x,i,i+lag//5+1,s,True)
                        if lag==5:
                            np.testing.assert_array_equal([path(b,j,d) for j,d in zip(i,s)],x.path)
                else:
                    payouts(b,part,i,i+shift+2,s,False)
        primary = group('results/ledger')
        intervals(191204,primary[primary.delay_min==5],group('results/paired'),'ridge','original')
        intervals(191205,group('follow/ledger'),group('follow/tests'),'response','stale')
        rows.append(dict(venue=venue,start=start,n=len(i),max_error=err,events=len(events),
                         settlements=len(primary)+len(group('follow/ledger')),intervals=4))
    assert sum(x['n'] for x in rows)==1021
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
