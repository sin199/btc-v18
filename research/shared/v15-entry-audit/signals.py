"""Inputs at decision time only. The old outcome columns never enter the filters."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
VERS = BASE/'codex-b/versions'
STEP = 300_000
SLOT = 96*STEP
D = 288
ORIGIN = 1765843200000
START = 275*D
QR = ('bn', 'V15')
SOURCES = {'bn':QR, 'refit':('bn','R15x'), 'okx':('okx','V15')}
if not __debug__:
    raise RuntimeError('Run with assertions on')


def inputs(until, key='bn'):
    venue, method = SOURCES[key]
    n = START + until*D
    def bars(v):
        a = np.fromfile(BASE/('binance.bin' if v=='bn' else 'okx.bin'),dtype='<f8')
        a = a.reshape(-1,10 if v=='bn' else 9)[:n].copy()
        np.testing.assert_array_equal(a[:,0],ORIGIN+np.arange(n)*STEP)
        assert np.isfinite(a).all() and (a[:,1:5]>0).all()
        o,h,l,c = a[:,1:5].T
        assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
        return a
    def rates(v):
        path = BASE/'codex-b/data'/f'{v}-funding.csv'
        a = pd.read_csv(path,float_precision='round_trip')
        tail = pd.read_csv(VERS/'last-funding.csv',float_precision='round_trip')
        a = pd.concat([a,tail.loc[tail.venue==v,a.columns]])
        slot = ((a.ts_ms + SLOT//2)//SLOT)*SLOT
        assert ((slot-a.ts_ms).abs()<=1000).all()
        a = a.set_index(slot).loc[:ORIGIN+n*STEP].copy()
        assert (a.index.to_series().diff().dropna()==SLOT).all()
        assert a.index[-1]==ORIGIN+n*STEP and np.isfinite(a.rate).all()
        return a
    a = pd.read_csv(VERS/'results/decisions.csv.gz',usecols=['i','venue',method])
    a = a[(a.venue==venue)&(a.i<n)].set_index('i')[method]
    np.testing.assert_array_equal(a.index,np.arange(START,min(n,365*D-12)))
    a = a[a!=0]
    assert a.isin([-1,1]).all()
    signals = pd.DataFrame({'i':a.index,'side':a.to_numpy(dtype=int)})
    bn = bars('bn')
    tape = bn if venue=='bn' else bars(venue)
    assert ((bn[START:,7]>=0)&(bn[START:,7]<=bn[START:,5])).all()
    return signals, bn, tape, rates('bn'), rates(venue)


def hour_indicators(bars):
    # right-indexed 12-bar buckets, only complete hours
    h = bars[:len(bars)//12*12].reshape(-1,12,10)
    high = pd.Series(h[:,:,2].max(axis=1))
    low = pd.Series(h[:,:,3].min(axis=1))
    c = pd.Series(h[:,-1,4])
    up, dn = high.diff(), -low.diff()
    def smooth(x):
        return x.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    pos = smooth(up.where((up>0)&(up>dn),0))
    neg = smooth(dn.where((dn>0)&(dn>up),0))
    adx = smooth(100*(pos-neg).abs()/(pos+neg))
    atr = smooth(np.maximum(high,c.shift())-np.minimum(low,c.shift()))
    gap = c.ewm(span=20,adjust=False).mean()/c.ewm(span=50,adjust=False).mean()-1
    return pd.DataFrame(dict(gap=gap,adx=adx,atr=atr/c))


def context(bars, rates, micro=None):
    n = len(bars)
    t = bars[:,0].astype('int64') + STEP
    b = pd.DataFrame(bars,columns=['t','o','h','l','c','v','q','buy','index','mark'])
    h = hour_indicators(bars).reindex((np.arange(n)+1)//12-1).reset_index(drop=True)
    vol = b.v.rolling(3).sum()
    if micro is None:
        micro = pd.read_csv(BASE/'micro.csv',usecols=['oi','accounts','top'],nrows=n)
    m = micro.shift(2).where(lambda f:f>0)
    # Apply a two-row lag to OI/ratios, and exclude any settlement at T.
    r = rates.rate
    skew = (r.rolling(3).mean()-r.shift(3).rolling(90).median())*10000
    latest = skew.reindex(t-1,method='ffill').to_numpy()
    grid = pd.read_csv(HERE.parent/'v21-repeat/results/grid.csv.gz',
                       usecols=['t','side','chosen','prior','window','period','shift'])
    grid = grid[(grid.period=='main') & (grid['shift']==0)].set_index('t')
    grid = grid.loc[:t[-1]]
    assert grid.index.is_unique and (np.diff(grid.index)==SLOT).all()
    grid['active'] = grid.chosen & (grid.prior>0) & grid.window.eq('open') & (grid.side<0)
    # The first 5 minutes after a V21 boundary cannot inherit an expired decision.
    target = (t//SLOT)*SLOT
    ready = t-target >= STEP
    state = grid.reindex(target)
    assert state.iloc[START:].notna().all().all()
    x = pd.DataFrame(dict(gap=h.gap,adx=h.adx,atr=h.atr,
        move15=b.c/b.c.shift(3)-1,move60=b.c/b.c.shift(12)-1,
        flow=2*b.buy.rolling(3).sum()/vol-1,
        volume=vol/vol.shift(3).rolling(D).median(),
        oi=m.oi/m.oi.shift(12)-1, funding=latest,
        accounts=np.log(m.accounts/m.accounts.shift(1).rolling(7*D,min_periods=6*D).median()),
        top=np.log(m.top/m.top.shift(1).rolling(7*D,min_periods=6*D).median()),
        v21=np.where(ready,state.side.to_numpy(),0),
        short21=ready & state.active.eq(True).to_numpy()))
    ceiling = b.h.shift(1).rolling(12).max()
    floor = b.l.shift(1).rolling(12).min()
    x['above'] = b.c>ceiling
    x['below'] = b.c<floor
    x['fail_up'] = (b.h>ceiling)&(b.c<=ceiling)
    x['fail_dn'] = (b.l<floor)&(b.c>=floor)
    return x


def build(signals, ctx):
    idx = signals.i.to_numpy()
    s = signals.side.to_numpy()
    x = ctx.iloc[idx].reset_index(drop=True)
    assert np.isfinite(x.drop(columns=['oi','accounts','top']).to_numpy(float)).all()
    long = s>0
    trend = (x.gap*s>0) & (x.adx>=25)
    active = x.flow*s>0
    spike = x.volume>=1.5
    aligned = active & spike
    grow = x.oi>0
    carry = x.funding*s<0
    crowd = (s*x.accounts<=0) & (s*x.top<=0)
    brk = np.where(long,x.above,x.below)
    sweep = np.where(long,x.fail_dn,x.fail_up)
    failed = np.where(long,x.fail_up,x.fail_dn)
    votes = sum(y.astype(int) for y in [trend,aligned,grow,carry,crowd])
    complete = x[['oi','accounts','top']].notna().all(axis=1)
    rules = pd.DataFrame(dict(all_signals=np.ones(len(idx),bool),long=long,short=~long,
        trend=trend,range_adx=x.adx<20,flow=active,volume=spike,flow_volume=aligned,
        oi_up=grow,funding=carry,uncrowded=crowd,breakout=brk,sweep=sweep,
        avoid_false=~failed,v21_trend=x.v21*s>0,v21_short=x.short21 & ~long,
        v21_veto=~(x.short21 & long),trend_flow=trend&aligned,oi_flow=grow&active,
        funding_crowd=carry&crowd,break_flow=brk&aligned,sweep_flow=sweep&active,
        vote=(votes>=3)&~failed&complete))
    features = pd.DataFrame(dict(side=s,adx=x.adx,atr=x.atr,volume=np.log(x.volume),
        trend=x.gap*s,m15=x.move15*s,m60=x.move60*s,flow=x.flow*s,oi=x.oi,
        accounts=x.accounts*s,top=x.top*s,funding=x.funding*s,breakout=brk,
        failed=failed,sweep=sweep,v21=x.v21*s,short21=x.short21))
    return rules,features.astype(float),np.clip(x.atr.to_numpy(),.005,.02)


def ridge(x, y):
    avg = np.nanmean(x,axis=0)
    scale = np.nanstd(x,axis=0)
    assert np.isfinite(avg).all()
    scale[scale<1e-10] = 1.
    z = norm(x,avg,scale)
    center = z.mean(axis=0)
    z = z-center
    t = y.clip(-300,300)
    w = np.linalg.solve(z.T@z+np.eye(z.shape[1])*len(x)*.3,z.T@(t-t.mean()))
    return dict(avg=avg.tolist(),scale=scale.tolist(),w=w.tolist(),
                bias=float(t.mean()-center@w),fit_n=len(y))


def norm(x,avg,scale):
    return np.nan_to_num((x-avg)/scale,nan=0.).clip(-5,5)


def predict(x, model):
    return norm(x,model['avg'],model['scale']) @ model['w'] + model['bias']
