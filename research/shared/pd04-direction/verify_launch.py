"""PD-04C alternative first-hit target, weighted least squares and independent inference."""
from verify import HERE, D, read, universe, np, pd, windows, argparse, Path, subprocess
from scipy.linalg import lstsq


def check(b,g):
    high,low,c,v = b[:,2:6].T
    labels = np.zeros(len(c)-12)
    for i in range(len(labels)):
        if v[i+2:i+13].min()<=0:
            labels[i] = np.nan
            continue
        x = b[i+2,1]
        for price in c[i+2:i+13]:
            if abs(price-x)>=(.005-1e-12)*x:
                labels[i] = 1 if price>x else -1
                break
    np.testing.assert_array_equal(labels[g.i],g.target)
    good = np.r_[np.zeros(D,bool),windows(v,D+1).min(1)>0]
    z = []
    for n in [3,12,48,288]:
        log = np.log(c)
        sd = np.sqrt(windows(np.diff(log)**2,n).sum(1))
        h,l = windows(high,n).max(1)[1:],windows(low,n).min(1)[1:]
        w = windows(v,n).sum(1)[1:]
        total = windows((high+low+c)*v,n).sum(1)[1:]
        avg = np.divide(total,3*w,out=np.zeros_like(w),where=w!=0)
        for a,d in [(log[n:]-log[:-n],sd),(2*c[n:]-h-l,h-l),(c[n:]-avg,h-l)]:
            z.append(np.r_[np.zeros(n),np.divide(a,d,out=np.zeros_like(a),where=d!=0)])
    X = np.column_stack(z)
    errors = []
    for day,part in g.groupby('fold'):
        tr = np.arange((day-90)*D,day*D-12)
        tr = tr[good[tr]&np.isfinite(labels[tr])]
        assert tr.max()+12<part.i.min()
        rms = np.linalg.norm(X[tr],axis=0)/np.sqrt(len(tr))
        design = np.clip(X/np.where(rms>0,rms,1),-5,5)
        mat = np.vstack([design[tr],np.eye(12)*np.sqrt(.1*len(tr))])
        params = lstsq(mat,np.r_[labels[tr],np.zeros(12)],lapack_driver='gelsy')[0]
        y = design[part.i]@params
        np.testing.assert_array_equal(np.sign(y),part.launch)
        errors.extend(abs(part.launch_score-y))
    assert max(errors)<1e-8
    return max(errors)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a new file')
    for folder,file in [(HERE,'LAUNCH.sha256'),(HERE,'SHA256SUMS'),(HERE,'VERIFY.sha256'),
                        (HERE.parent/'pd03-clock','INPUTS.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',file],cwd=folder,check=True)
    old = read('../w11-expansion/inputs/earlier.csv.gz')
    tests = read('launch/tests.csv')
    summary = read('launch/summary.csv')
    start_idx = np.random.default_rng(191206).integers(0,270,(10000,39))
    w = np.zeros((10000,270),np.int16)
    for j in range(270):
        np.add.at(w,(np.arange(len(w)),(start_idx[:,j//7]+j%7)%270),1)
    rows = []
    for (venue,start),g in read('launch/ledger.csv').groupby(['venue','start']):
        if start=='2024-12-16':
            b = old[old.venue==venue][list('tohlcv')].to_numpy()
        else:
            file = 'binance.bin' if venue=='bn' else 'okx.bin'
            b = np.fromfile(HERE/'../..'/file,dtype='<f8').reshape(365*D,-1)
        err = check(b,g)
        weight = w[:,g.i.to_numpy()//D-95]
        for r in tests[(tests.venue==venue)&(tests.start==start)].itertuples():
            delta = (g.launch==g.target).astype(int)-(g[r.control]==g.target).astype(int)
            sims = (weight*delta.to_numpy()).sum(1)/weight.sum(1)
            np.testing.assert_allclose([delta.mean(),*np.percentile(sims,[5/24,100-5/24])],
                                       [r.delta,r.lo,r.hi],atol=1e-12)
        for r in summary[(summary.venue==venue)&(summary.start==start)].itertuples():
            side = g[r.rule].to_numpy()
            assert r.right==(side==g.target).sum() and r.wrong==(-side==g.target).sum()
            assert r.quiet==(g.target==0).sum()
            ratio = b[g.i+12,4]/b[g.i+2,1]
            pnl = (ratio-1)*1e4*side*(1+1e-7)-(ratio+1)*7
            np.testing.assert_allclose([pnl.mean(),((ratio-1)*side>0).mean()],[r.net,r.expiry],atol=1e-9)
            available = dict(zip(g.i,side))
            early = 0
            for e,s,first in universe(b):
                for j in range(e-12,min(e-1,first)):
                    if available.get(j)!=s:
                        continue
                    if (s*(b[e,4]/b[j,4]-1)>=.0075-1e-12 and s*(b[e,4]/b[j+2,1]-1)>=.005-1e-12):
                        early += first-j>=3
                        del available[j]
                        break
            assert r.early==early
        rows.append(dict(venue=venue,start=start,n=len(g),max_error=err))
    assert len(tests)==12 and len(rows)==4
    pd.DataFrame(rows).to_csv(dest,index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
