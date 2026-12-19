"""Prepare time-stamped candidate and review inputs, without the new outcomes."""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VERS = ROOT/'codex-b/versions'
sys.path.insert(0, str(VERS))
from signals import (np, pd, T, N, D, BAR_MS, START, STOP, check_inputs, node,
                     refit15, logistic)

FIRST = 185*D


def candles(venue):
    filename,width = ('binance.bin',10) if venue=='bn' else ('okx.bin',9)
    b = np.fromfile(ROOT/filename,'<f8').reshape(N,width)
    np.testing.assert_array_equal(b[:,0],T+BAR_MS*np.arange(N))
    return b


def original(root,venue,b):
    f = pd.read_csv(root/f'versions/v17/study/{venue}-replay.csv',float_precision='round_trip')
    assert f.i.is_unique and f.i.is_monotonic_increasing
    assert (f.part.eq('earlier')==(f.i<START)).all()
    np.testing.assert_array_equal(f.t,b[f.i,0]+BAR_MS)
    np.testing.assert_array_equal(f['at'],f.t+BAR_MS)
    np.testing.assert_array_equal(f.price,b[f.i,4])
    np.testing.assert_array_equal(f.reference,b[f.i+1,4])
    assert (f.passDir==(f.valid&(f.dir>0))).all()
    frame = f[['i','s','limit','valid','dir','danger','passDir']].copy()
    frame.columns = ['i','side','limit','valid','direction','danger','passed']
    return frame


def retrain(root,k,b,work,log):
    # Use the published R15x regression, calibration and cooldown without any modifications.
    node(root,k,work,'design')
    splits=[]
    seeds=refit15(work/f'{k}-design.bin',b,splits)
    log.extend(dict(venue=k,**r) for r in splits)
    (work/f'{k}-seeds.json').write_text(json.dumps(seeds))
    node(root,k,work,'confirm')
    raw = pd.read_json(work/f'{k}-features.json',precise_float=True)
    i = raw.i.to_numpy()
    np.testing.assert_array_equal(i,[a[0] for a in seeds])
    s = np.array([a[1] for a in seeds])
    barrier = raw.limit.to_numpy()
    x = np.stack(raw.vector)
    valid = s*(b[i+1,4]-barrier)>0
    # The R17x fit can use only earlier valid candidates whose 30-minute label matured.
    right = np.zeros(len(i),bool)
    lost = np.zeros(len(i),bool)
    ready = i+6<N
    j = i[ready]
    right[ready] = s[ready]*(b[j+6,4]-b[j+1,4])>0
    lost[ready] = np.any(s[ready,None]*(b[j[:,None]+np.arange(2,7),4]-barrier[ready,None])<=0,axis=1)
    records=[]
    for day in range(185,365,30):
        tr = np.flatnonzero(valid&(i+6<day*D))
        te = np.flatnonzero((i>=day*D)&(i<(day+30)*D))
        assert i[tr[-1]]+6<day*D<=i[te[0]]
        direction = logistic(x,right,tr,te,.003,.05)
        rate = lost[tr].mean()
        danger = logistic(x,lost,tr,te,.003,.05)-np.log(rate/(1-rate))
        records.append(pd.DataFrame(dict(i=i[te],side=s[te],limit=barrier[te],valid=valid[te],
                        direction=direction,danger=danger,passed=valid[te]&(direction>0))))
        log.append(dict(venue=k,model='R17x',day=day,train_n=len(tr),
                        train_last_end=i[tr[-1]]+6,test_first=i[te[0]]))
    out = pd.concat(records,ignore_index=True)
    ref = pd.read_csv(VERS/'results/refit.csv',float_precision='round_trip').query('venue==@k')
    for col in ('i','side','limit','valid','direction','danger','passed'):
        np.testing.assert_allclose(out.loc[out.i>=START,col],ref[col],rtol=0,atol=1e-9)
    return out


def build(root,out):
    assert __debug__
    check_inputs(root)
    dest = Path(out)
    dest.mkdir(parents=True)
    ref = pd.read_csv(VERS/'results/decisions.csv.gz')
    log=[]
    for k in ['bn','okx']:
        b = candles(k)
        with tempfile.TemporaryDirectory() as w:
            refit = retrain(root,k,b,Path(w),log)
        old = ref[ref.venue==k]
        for src,full,original_name,confirmed in [('legacy',original(root,k,b),'V15','V17.1'),
                                                ('refit',refit,'R15x','R17x')]:
            z = full[full.i.between(FIRST,STOP-1)].copy()
            assert (np.diff(z.i)>6).all() and (z.side.abs()==1).all()
            np.testing.assert_array_equal(z.valid,z.side*(b[z.i+1,4]-z.limit)>0)
            for name,rows,shift in [(original_name,z,0),(confirmed,z[z.passed],1)]:
                t = rows[(rows.i+shift>=START)&(rows.i+shift<STOP)]
                hist = old[old[name]!=0]
                np.testing.assert_array_equal(t.i+shift,hist.i)
                np.testing.assert_array_equal(t.side,hist[name])
            # Danger is a relative log odds, not a probability. An invalidated call is separate.
            z['risk'] = z.valid&(z.danger>=.32)
            z.to_csv(dest/f'{k}-{src}.csv',index=False,float_format='%.17g')
            print(k,src,len(z),int((z.i>=START).sum()),flush=True)
    pd.DataFrame(log).to_csv(dest/'boundaries.csv',index=False,float_format='%.17g')


if __name__=='__main__':
    build(*[Path(p).resolve() for p in sys.argv[1:]])
