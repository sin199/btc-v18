"""Versioned data and causal V19 Clean control for the all-bar comparison."""
from pathlib import Path
import sys
import subprocess
import tempfile
import os

os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
HERE = Path(__file__).resolve().parent
W09 = HERE.parent/'w09-diagnosis'
sys.path.insert(0,str(W09))
import grid
from grid import D,N,F,T,ROOT,read,lag,roll,utc,np,pd
from audit09 import universe,net

STOP = grid.END+72
VENUES = ('bn','okx')
SPLITS = dict(**grid.PERIODS,extra=(grid.END,STOP))
SEGS = range(95,366,30)


def tests(d):
    return np.concatenate([np.arange(max(lo,d*D),min(hi-12,(d+30)*D))
                           for lo,hi in SPLITS.values()])


def indices(d):
    tr = np.arange((d-90)*D,(d-30)*D-12)
    cal = np.arange((d-30)*D,d*D-12)
    te = tests(d)
    assert tr[-1]+12<cal[0] and cal[-1]+12<te[0] and te[-1]+12<STOP
    return tr,cal,te


def inputs(k,tape):
    old,x,_,_ = grid.market(k)
    flow = tape[k]
    np.testing.assert_allclose(old[:,:6],flow[:,:6],rtol=0,atol=1e-6)
    extra = read(HERE/'extra.csv').query('venue==@k')
    b = np.vstack([old,extra['t o h l c v q index mark'.split()].to_numpy()])
    ok = np.isclose(extra.total,extra.v,atol=1e-6,rtol=1e-7)&extra.buy.between(0,extra.v)
    np.testing.assert_array_equal(ok,extra.ok)
    buy = np.r_[flow[:,-1],np.where(ok,extra.buy,np.nan)]
    np.testing.assert_array_equal(b[:,0],T+F*np.arange(STOP))
    assert np.isfinite(b).all() and (b>0).all()
    _,o,h,l,c,v,q,idx,mark = b.T
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    assert (q/v>=l-.01).all() and (q/v<=h+.01).all()
    assert all((abs(c/ref-1)<.05).all() for ref in (idx,mark))
    assert (np.isnan(buy)|((buy>=0)&(buy<=v))).all()
    return b,buy,x


def controls(k,b,x,temp):
    _,p = grid.features(b)
    t = np.arange(STOP)
    full = np.column_stack([p,grid.htf(b,t,12),grid.htf(b,t,48)])
    np.testing.assert_allclose(x[5*D:],full[5*D:len(x)],atol=1e-12,rtol=0)
    ret = np.log(b[:,4]/lag(b[:,4]))
    sigma = np.sqrt(.5*(roll(ret**2,12)+roll(ret**2,D)))
    folds = read(W09/'results/folds.csv').query('venue==@k').set_index('seg')
    tables = []
    for d in SEGS:
        table,meta = grid.estimate(b,full,sigma,d,*indices(d),temp)
        assert meta['selected']==folds.at[d,'selected']
        np.testing.assert_allclose(meta['cut19'],folds.at[d,'cut19'],rtol=0,atol=1e-12)
        tables.append(table[['seg','up','down','cut']].assign(target=meta['selected']))
    scores = pd.concat(tables)
    assert scores.index.is_unique and scores.index.is_monotonic_increasing
    ref = read(W09/'results/calls.csv.gz').query("venue==@k and policy=='Clean'")
    for period,(lo,hi) in grid.PERIODS.items():
        r = scores.loc[lo:hi-13]
        sent = grid.onset.fire(r.index.to_numpy(),np.sign(r.up-r.down).astype(int).to_numpy(),
                               np.maximum(r.up,r.down).to_numpy(),r.cut.to_numpy())
        check = ref[ref.period==period]
        assert dict(zip(check.i,check.side))==sent
    return scores


def build(folder):
    if not __debug__ or folder.exists():
        raise ValueError('Enable assertions and use a new directory')
    for path,manifest in [(HERE,'INPUTS.sha256'),(W09,'INPUTS.sha256'),(W09,'SHA256SUMS'),
                          (ROOT,'CHECKSUMS'),(grid.W,'INPUTS.sha256'),(grid.W,'SHA256SUMS')]:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=path,check=True)
    folder.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        subprocess.run([sys.executable,'-B',str(W09/'flows.py'),str(temp/'flow.npz')],check=True)
        grid.prepare(temp)
        with np.load(temp/'flow.npz') as tape:
            for k in VENUES:
                b,buy,x = inputs(k,tape)
                ref = controls(k,b,x,temp)
                np.savez_compressed(folder/(k+'.npz'),b=b,buy=buy)
                ref.to_csv(folder/(k+'.csv'),index_label='i')
                print(k,'W09 controls verified',len(ref),flush=True)


def load(folder):
    data,ref = {},{}
    for k in VENUES:
        with np.load(folder/(k+'.npz')) as a:
            data[k] = a['b'],a['buy']
        ref[k] = read(folder/(k+'.csv')).set_index('i')
    return data,ref


if __name__=='__main__':
    build(Path(sys.argv[1]).resolve())
