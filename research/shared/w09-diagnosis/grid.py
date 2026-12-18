"""Reconstruct the W08 grid, isolate the test mask, then refit with price inputs only."""
from contextlib import chdir
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
W = HERE.parent/'w08-onset'
ROOT = HERE.parents[1]
sys.path.insert(0,str(W))
import onset
from simulate import (T,N,D,load,np,pd,fit,factors,makepaths,native,features,htf,lag,roll)
from delivery import send,rematch

F = 300000
END = N+2*D
PERIODS = dict(main=(275*D,N),prior=(95*D,275*D),tail=(N,END))
read = lambda path: pd.read_csv(path,float_precision='round_trip')
utc = lambda i: pd.to_datetime(T+(i+1)*F,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')


def market(k):
    with chdir(ROOT):
        b = load(k)
        _,base,_,valid = factors(b,k)
    tail = read(HERE/'tail.csv').query('venue==@k')
    extra = tail.drop(columns='venue').to_numpy()
    b = np.vstack([np.delete(b,7,axis=1) if k=='bn' else b,extra])
    np.testing.assert_array_equal(b[:,0],T+F*np.arange(END))
    assert np.isfinite(b).all() and (b>0).all()
    _,o,h,l,c,v,q,idx,mark = b.T
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    assert (q/v>=l-.01).all() and (q/v<=h+.01).all()
    assert all((abs(c/x-1)<.05).all() for x in (idx,mark))
    _,p = features(b)
    ix = np.arange(END)
    x = np.column_stack([p,htf(b,ix,12),htf(b,ix,48)])
    # HTF indexing before the first full period is unused.
    assert np.isfinite(x[5*D:]).all() and x.shape==(END,37)
    np.testing.assert_allclose(x[5*D:N],base[5*D:],rtol=0,atol=1e-12)
    r = np.log(c/lag(c))
    sigma = np.sqrt(.5*(roll(r*r,12)+roll(r*r,D)))
    assert (sigma[5*D:]>0).all()
    return b,x,sigma,valid


def rolling_cut(cal,test,threshold):
    n = 7*D
    rank = int(np.count_nonzero(cal<threshold))*n//len(cal)
    assert 0<=rank<n and len(cal)>=n
    past = np.r_[cal[-n:],test]
    # Window ends one observation before the current decision.
    line = pd.Series(past).rolling(n).quantile(rank/(n-1),interpolation='nearest')
    out = line.to_numpy()[n-1:-1]
    for i in (0,len(test)//2,len(test)-1):
        assert out[i]==np.sort(past[i:i+n])[rank]
    return out


def estimate(b,x,sigma,seg,tr,cal,te,temp):
    assert tr[-1]+12<cal[0] and cal[-1]+12<te[0] and te[-1]+12<len(b)
    ids = np.sort(np.random.default_rng(181500+seg).choice(tr,1024,replace=False))
    ix = np.r_[cal,te]
    y = fit(x,tr,ix,b)
    paths = makepaths(b,sigma,ids,ix)
    def scores(folder):
        with chdir(folder):
            counts = native(*paths)
        z = (counts[:,:2]+(2*y[:,None]-1)*counts[:,2:])/2048
        assert (z>=0).all() and (z<=1).all()
        return z,np.sign(z[:,0]-z[:,1]).astype(int),z.max(1)
    a,p,price = scores(temp)
    z,s,v = scores(temp/'onset')
    assert (z<=a+1e-14).all()
    m = len(cal)
    cut18 = np.quantile(price[:m],.98)
    budget = len(onset.fire(cal,p[:m],price[:m],cut18))
    cut,n = onset.calibrate(cal,s[:m],v[:m],budget)
    out = pd.DataFrame(dict(i=te,seg=seg,price_side=p[m:],price_score=price[m:],price_cut=cut18,
                  side=s[m:],score=v[m:],cut=cut,up=z[m:,0],down=z[m:,1])).set_index('i')
    out['rolling'] = rolling_cut(v[:m],v[m:],cut)
    log = dict(seg=seg,train=len(tr),cal=len(cal),test=len(te),train_target=tr[-1]+12,
               cal_start=cal[0],cal_target=cal[-1]+12,test_start=te[0],
               bank_last=ids[-1]+12,budget=budget,selected=n,cut18=cut18,cut19=cut)
    return out,log


def sent(grid,prefix=''):
    s,v,c = [grid[prefix+name] for name in ('side','score','cut')]
    raw = s[(s!=0)&(v>=c)]
    return send(raw.to_dict(),'Price')


def prepare(temp):
    subprocess.run(['g++','-O3','-std=c++17','-shared','-fPIC',str(ROOT/'paths.cpp'),
                    '-o',str(temp/'calc.so')],check=True)
    (temp/'onset').mkdir()
    onset.build(temp/'onset')


def grids(k,b,x,sigma,valid,temp,logs):
    ref = read(W/'results/scores.csv.gz')
    ref = ref[(ref.venue==k)&~ref.cal].set_index('i')
    old = read(W/'earlier/alerts.csv').query('venue==@k')
    records = []
    for period,(start,stop) in PERIODS.items():
        full,fixed,archive = [],[],[]
        for seg in range(start//D,stop//D,30):
            tr = np.arange((seg-90)*D,(seg-30)*D-12)
            cal = np.arange((seg-30)*D,seg*D-12)
            te = np.arange(seg*D,min((seg+30)*D,stop-12))
            rebuilt,log = estimate(b,x,sigma,seg,tr,cal,te,temp)
            full.append(rebuilt)
            use = period!='prior'
            orig,info = rebuilt,log
            if use and not valid[np.r_[tr,cal]].all():
                orig,info = estimate(b,x,sigma,seg,tr[valid[tr]],cal[valid[cal]],te,temp)
            fixed.append(orig)
            select = valid[te] if period=='main' else np.ones(len(te),bool)
            original = orig.loc[te[select]]
            if period=='main':
                frozen = ref[ref.seg==seg][original.columns.drop('rolling')]
                np.testing.assert_array_equal(original.index,frozen.index)
                np.testing.assert_allclose(original[frozen.columns].values,frozen.values,atol=1e-12,rtol=0)
                original = frozen
            if period=='tail':
                params = json.loads((HERE.parent/'v19-live/models.json').read_text())[k]
                np.testing.assert_allclose([info['cut18'],info['cut19']],
                                           [params['priceCut'],params['cut']],rtol=0,atol=1e-12)
            archive.append(original)
            logs.append(dict(venue=k,period=period,**log,old_train=info['train'],old_cal=info['cal'],
                       old_test=len(original),old_cut18=info['cut18'],old_cut19=info['cut19']))
        a,f,g = [pd.concat(z) for z in [archive,fixed,full]]
        for frame in (a,f,g):
            assert frame.index.is_unique and frame.index.is_monotonic_increasing
        if period=='prior':
            for col,prefix in (('Onset',''),('Price','price_')):
                lines = old[old[col]!=0]
                assert sent(a,prefix)==dict(zip(lines.i,lines[col]))
        elif period=='main':
            calls = read(W/'results/Onset.csv').query('venue==@k')
            assert sent(a)==dict(zip((calls.t-T)//F-1,calls.s))
            assert sent(a)==sent(f.loc[a.index])
        for mode,frame in [('Archive',a),('Fill',f),('Clean',g)]:
            records.append(frame.reset_index().assign(period=period,mode=mode,venue=k))
        print('grid',k,period,len(a),len(f),len(g),flush=True)
    return pd.concat(records,ignore_index=True)


def rebuild(dest):
    import tempfile
    assert __debug__
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        prepare(temp)
        logs = []
        for k in ('bn','okx'):
            b,x,v,valid = market(k)
            table = grids(k,b,x,v,valid,temp,logs)
            table.to_pickle(dest/(k+'.pkl'))
        pd.DataFrame(logs).to_csv(dest/'folds.csv',index=False)


if __name__=='__main__':
    rebuild(Path(sys.argv[1]).resolve())
