"""Build causal decisions independently from the historical plug-in. No outcome inputs."""
from functools import lru_cache
from pathlib import Path
import sys
import subprocess
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W09,W10 = HERE.parent/'w09-diagnosis',HERE.parent/'w10-launch'
sys.path.insert(0,str(W09))
D,F,DAY = 288,300000,86400000
NY = 'America/New_York'
VENUES = ('bn','okx')
BANDS = dict(older=('2022-01-01','2024-12-18'),earlier=('2024-12-18','2025-12-18'),
             recent=('2025-12-18','2026-12-18'),prior=('2026-03-21','2026-09-17'),
             main=('2026-09-17','2026-12-16'))


def stamp(s):
    return pd.Timestamp(s,tz='UTC').value//1_000_000


def read(path):
    return pd.read_csv(path,float_precision='round_trip')


def tape(k):
    assert __debug__ and k in VENUES
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE,check=True)
    early = read(HERE.parent/'w11-expansion/inputs/earlier.csv.gz')
    early = early[early.venue==k].iloc[:,:6].to_numpy()
    assert len(early)==365*D
    if k=='bn':
        with np.load(HERE.parent/'v21-trend/inputs/candles.npz') as src:
            x = src['perp'][:,:5]
        np.testing.assert_allclose(x[-len(early):],early[:,1:],rtol=1e-10,atol=1e-6)
        t = stamp('2021-03-01')+F*np.arange(len(x))
        old = np.column_stack([t,x])
        early = np.vstack([old[:-len(early)],early])
    filename,width = ('binance.bin',10) if k=='bn' else ('okx.bin',9)
    base = np.fromfile(ROOT/filename,'<f8').reshape(-1,width)[:,:6]
    extra = read(W09/'tail.csv')
    b = np.vstack([early,base,extra[extra.venue==k].iloc[:,:6].to_numpy()])
    t,o,h,l,c,v = b.T
    assert t[0]%DAY==0 and t[-1]+F==stamp('2026-12-18')
    np.testing.assert_array_equal(np.diff(t),F)
    assert np.isfinite(b).all() and (b[:,:5]>0).all() and (v>=0).all()
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    assert (h[v==0]==l[v==0]).all()
    return b


def grid(b):
    t,c,v = b[:,0],b[:,4],b[:,5]
    close = pd.to_datetime(t.astype('int64')+F,unit='ms',utc=True)
    local = close.tz_convert(NY)
    slot = np.where((local.minute==15)&np.isin(local.hour,[7,9,11]),local.hour,0)
    work = np.asarray(local.weekday<5)
    ready = pd.Series(v>0).rolling(13).sum().to_numpy()==13
    momentum = np.full(len(t),np.nan)
    momentum[12:] = (c[12:]-c[:-12])/c[:-12]*10000
    watch = (slot==9)&work&ready
    action = np.where(watch&(abs(momentum)>=14-1e-8),np.sign(momentum),0).astype(int)
    assert (np.diff(np.flatnonzero(action))>6).all()
    return pd.DataFrame(dict(t=t.astype('int64'),slot=slot,weekday=work,ready=ready,
                             trailing=momentum,watch=watch,side=action))


def segments(k,b):
    for period,(start,stop) in BANDS.items():
        if k=='okx' and period=='older':
            continue
        lo,hi = [(stamp(d)-int(b[0,0]))//F for d in (start,stop)]
        assert lo>=D and hi<=len(b) and lo%D==hi%D==0
        yield period,lo,hi


def clocks(b,g,lo,hi):
    v = g.iloc[lo:hi]
    days = np.arange(lo,hi,D)
    ref = pd.DataFrame(index=days//D)
    ref['date'] = pd.to_datetime(b[days,0],unit='ms',utc=True).strftime('%Y-%m-%d')
    for h in (7,9,11):
        j = v.index[v.slot==h].to_numpy()
        np.testing.assert_array_equal(j//D,days//D)
        z = np.where((b[j+2,5]>0)&(b[j+12,5]>0),10000*(b[j+12,4]/b[j+2,1]-1),np.nan)
        ref[f'g{h}'] = z
        if h==9:
            ref['i'] = j
            ref['T_ms'] = g.t.to_numpy()[j]+F
            ref['weekday'] = g.weekday.to_numpy()[j]
            ref['dst'] = (j%D==158)  # 13:10 UTC open, 13:15 close
            assert np.isin(j%D,[158,170]).all()
            for name in ['ready','trailing','side']:
                ref[name] = g[name].to_numpy()[j]
    ref['paired'] = np.isfinite(ref[['g7','g9','g11']]).all(axis=1)
    return ref.reset_index(drop=True)


@lru_cache(maxsize=2)
def weights(n):
    # Keep inactive days as zero-weight observations on the original calendar.
    rng = np.random.default_rng(191212)
    mat = np.zeros((10000,n),np.uint8)
    for j in range(0,10000,250):
        starts = rng.integers(n,size=(250,(n+6)//7,1))
        draw = ((starts+np.arange(7))%n).reshape(250,-1)[:,:n]
        ix = draw+np.arange(250)[:,None]*n
        mat[j:j+250] = np.bincount(ix.ravel(),minlength=250*n).reshape(250,n)
    assert (mat.sum(axis=1)==n).all()
    return mat.astype(float)


def interval(series):
    v = np.asarray(series,float)
    w = weights(len(v))
    count = w@np.isfinite(v).astype(float)
    sums = w@np.nan_to_num(v)
    valid = count>0
    assert valid.sum()>=9900
    lo,hi = np.quantile(sums[valid]/count[valid],[.00625,.99375])
    return dict(low=lo,high=hi,valid=valid.sum())


def timing(frame):
    use = frame.weekday
    for name,choose in [('work',use),('weekend',~use),('summer',use&frame.dst),('winter',use&~frame.dst)]:
        ok = choose&frame.paired
        a,b,c = [(abs(frame['g'+str(h)])>=50-1e-8).astype(float).where(ok) for h in (7,9,11)]
        diff = b-(a+c)/2
        yield dict(group=name,days=choose.sum(),n=ok.sum(),missing=(choose&~ok).sum(),
                   count07=a.sum(),count09=b.sum(),count11=c.sum(),rate07=a.mean(),rate09=b.mean(),
                   rate11=c.mean(),control=(a.mean()+c.mean())/2,gain=diff.mean(),**interval(diff))
