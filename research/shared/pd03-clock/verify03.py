"""Independent replay. No import of clock03, W09 or budget."""
import argparse
from pathlib import Path
import subprocess
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
D,N = 288,105120


def read(path):
    return pd.read_csv(ROOT/path,float_precision='round_trip')


def signals(b):
    r2 = np.diff(np.log(b[:,4]))**2
    rv = np.r_[np.full(12,np.nan),np.sqrt(np.convolve(r2,np.ones(12),'valid'))]
    day = np.r_[np.full(D,np.nan),np.sqrt(np.convolve(r2,np.ones(D)/24,'valid'))]
    bad = np.r_[0,np.cumsum(b[:,5]<=0)]
    i = np.arange(65*D,N-12)
    h = i[:,None]-2016*np.arange(1,9)
    assert (h+12<i[:,None]).all() and h.min()>=288
    good = (bad[h+13]==bad[h-288])&(day[h]>0)
    w = np.where(good,rv[h+12]/day[h],np.nan)
    usable = (bad[i+1]==bad[i-12])&(good.sum(1)>=6)
    raw = np.where(usable,rv[i],np.nan)
    adj = raw*np.nanmedian(w,axis=1)
    for score in [raw,adj]:
        sent,thresholds = {},[]
        for d in range(95,365):
            start = (d-65)*D
            history = np.sort(score[start-30*D:start])
            history = history[np.isfinite(history)]
            cut = np.interp((len(history)-1)*.98,np.arange(len(history)),history)
            thresholds.append(cut)
            remaining = 4
            for j in range(start,min(start+D,len(i))):
                k = i[j]
                s = np.sign(b[k,4]-b[k-12,4])
                if remaining and score[j]>=cut and s and (not sent or k-last>6):
                    sent[k] = int(s)
                    last = k
                    remaining -= 1
        yield sent,thresholds


def events(b,calls,signed):
    c = b[:,4]
    previous = {1:0,-1:0}
    free = set(calls)
    hits = []
    for e in range(12,N):
        ref = c[e-12]
        s = 1 if c[e]>ref else -1
        if abs(c[e]-ref)<(.01-1e-12)*ref:
            continue
        duplicate = e-previous[s]<=12
        previous[s] = e
        if duplicate or e<95*D+12:
            continue
        first = e-11
        while s*(c[first]-ref)<(.0025-1e-12)*ref:
            first += 1
        slot = np.nan
        for j in range(e-12,min(e-1,first,N-12)):
            if j not in free or (signed and calls[j]!=s):
                continue
            x = b[j+2,1]
            if s*(c[e]-c[j])>=(.0075-1e-12)*c[j] and s*(c[e]-x)>=(.005-1e-12)*x:
                free.remove(j)
                slot = j
                break
        hits.append((e,s,first,slot))
    return np.array(hits)


def cash(b,book,sent):
    for lag,g in book.groupby('delay_min'):
        assert len(g)==len(sent) and dict(zip(g.i,g.side))==sent
        i = g.i.to_numpy()
        np.testing.assert_array_equal(g.decision_ms,b[i,0]+300000)
        assert (b[i+lag//5+1,5]>0).all() and (b[i+12,5]>0).all() and g.valid.all()
        change = b[i+12,4]/b[i+lag//5+1,1]-1
        np.testing.assert_array_equal(g.correct,g.side*change>0)
        for f,l in [(0,0),(5,2),(10,5)]:
            pnl = 1e4*change*g.side*(1+f*l/1e8)-(change+2)*(f+l)
            np.testing.assert_allclose(pnl,g['bp'+str(f+l)],atol=1e-9,rtol=0)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Keep assertions and use a new file')
    for name in ['INPUTS','SHA256SUMS','BUDGET']:
        subprocess.run(['sha256sum','-c','--quiet',name if name=='SHA256SUMS' else name+'.sha256'],cwd=ROOT,check=True)
    all_data = {name:read(name+'.csv') for name in ('results/ledger','results/daily','results/events',
                'results/tests','results/metrics','capped/calls','capped/summary')}
    old = read('../w11-expansion/inputs/earlier.csv.gz')
    starts = np.random.default_rng(191203).integers(0,270,(10000,39))
    counts = np.zeros((10000,270),np.int16)
    for k in range(270):
        np.add.at(counts,(np.arange(len(starts)),(starts[:,k//7]+k%7)%270),1)
    results = []
    for (venue,start),table in all_data['results/ledger'].groupby(['venue','start']):
        def get(name):
            x = all_data[name]
            return x[(x.venue==venue)&(x.start==start)]
        if start=='2024-12-16':
            b = old.loc[old.venue==venue,list('tohlcv')].to_numpy()
        else:
            name = 'binance' if venue=='bn' else 'okx'
            b = np.fromfile(ROOT/f'../../{name}.bin',dtype='<f8').reshape(N,-1)
        controls = list(signals(b))
        rv,clock = [x[0] for x in controls]
        capped = {}
        for i,s in clock.items():
            if len(capped)<sum(j<=i for j in rv):
                capped[i] = s
        controls.append((capped,None))
        dist = []
        for label,(calls,cuts) in zip(['RV','Clock','Limited'],controls):
            limited = label=='Limited'
            book = get('capped/calls') if limited else table[table.policy==label]
            cash(b,book,calls)
            if not limited:
                daily = get('results/daily')
                np.testing.assert_allclose(daily[daily.policy==label].cut,cuts,atol=1e-11,rtol=0)
            for mode in ['timing','signed']:
                ev = events(b,calls,mode=='signed')
                e,s,f,j = ev.T
                early = f-j>=3
                if limited:
                    m = get('capped/summary')
                    m = m[m.signed==(mode=='signed')]
                else:
                    stored = get('results/events')
                    part = stored[(stored.policy==label)&(stored['mode']==mode)]
                    np.testing.assert_equal(ev,part[['e','side','first','i']].to_numpy())
                    m = get('results/metrics')
                    m = m[(m.policy==label)&(m['mode']==mode)]
                    if mode=='timing':
                        hist = lambda arr:np.bincount(np.asarray(arr,dtype=int)//D-95,minlength=270)
                        mult = lambda arr:(counts*arr).sum(1)
                        dist.append(2*mult(hist(e[early]))/mult(hist(e)+hist(list(calls))))
                for z in m.itertuples():
                    active = int(z.delay_s<90)
                    assert z.received==active*len(calls) and z.hits==active*np.isfinite(j).sum()
                    assert z.early==active*(f-j>=2+int(z.delay_s>0)).sum()
                    assert z.missed==len(e)-z.hits and z.unmatched==z.received-z.hits
                results.append(dict(venue=venue,start=start,policy=label,mode=mode,
                                    n=len(calls),events=len(ev),early=early.sum(),settlements=len(book)))
        test = get('results/tests').iloc[0]
        np.testing.assert_allclose(np.percentile(dist[1]-dist[0],[.625,99.375]),[test.lo,test.hi],atol=1e-12)
    assert len(results)==24
    pd.DataFrame(results).to_csv(dest,index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
