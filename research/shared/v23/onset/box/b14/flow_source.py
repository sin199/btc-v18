"""Five-minute BTC taker-buy volume aligned exactly to B13 close times."""
import gzip
import json
import os
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
R = Path(os.environ['B14_RESEARCH']) if 'B14_RESEARCH' in os.environ else HERE.parents[4]
V23 = R/'shared/v23'
FIRST, STEP, N = 1765843200000, 300000, 365*288
START, STOP = 1797379200000,1798820400000
F = ['open','high','low','close','volume']


def align(b, a):
    """Require the same OHLCV and close clock, preventing joins by price or row number."""
    np.testing.assert_array_equal(b.t,a.t)
    np.testing.assert_allclose(b[F],a[F],atol=1e-8,rtol=0)


def historical(venue, b):
    name,width = ('binance.bin',10) if venue=='bn' else ('okx.bin',9)
    x = np.fromfile(R/name,'<f8').reshape(N,width)
    np.testing.assert_array_equal(b.t, x[:,0]+STEP)
    np.testing.assert_allclose(b[F],x[:,1:6],rtol=0,atol=1e-8)
    o,h,l,c,v = x[:,1:6].T
    if venue=='bn':
        with np.load(R/'minute.npz') as z:
            cc,vv,buy = z['c'],z['v'],z['buy']
        np.testing.assert_allclose(x[:,7],buy.sum(1),atol=1e-7,rtol=0)
        good = np.ones(N,dtype=bool)
        last = None
    else:
        first = pd.read_csv(R/'shared/w05-absorption/history/minutes.csv.gz',float_precision='round_trip')
        np.testing.assert_array_equal(first.t,FIRST+np.arange(len(first))*60000)
        a = first['trades first last o h l c sats buy_sats'.split()].to_numpy(float)
        a[:,7:] /= 1e8
        with np.load(R/'okx-minute.npz') as z:
            tape = np.concatenate([a.reshape(-1,5,9),z['a'][:,:,:9]])
        count,start,end,oo,hh,ll,cc,vv,buy = tape.transpose(2,0,1)
        valid = np.isfinite(tape).all(2)&(count>0)&(end-start+1==count)
        valid &= start==np.r_[start[0,0],end.ravel()[:-1]+1].reshape(-1,5)
        valid[:len(a)//5] &= first.consecutive.to_numpy().reshape(-1,5)==1
        valid &= (ll>0)&(ll<=np.minimum(oo,cc))&(hh>=np.maximum(oo,cc))
        good = valid.all(1)&(oo[:,0]==o)&(hh.max(1)==h)&(ll.min(1)==l)
        last = int(end[-1,-1])
    good &= ((cc>=l[:,None])&(cc<=h[:,None])&(vv>0)&(buy>=0)&(buy<=vv+1e-8)).all(1)
    good &= (cc[:,-1]==c)&np.isclose(vv.sum(1),v,rtol=0,atol=1e-8)
    np.testing.assert_array_equal(b.t[~good],[] if venue=='bn' else [1768342500000,1785578700000])
    return np.where(good,x[:,7] if venue=='bn' else buy.sum(1),np.nan),last


def okx_extra(b, cached, last):
    g = pd.read_csv(HERE/'okx-tape.csv.gz')
    np.testing.assert_array_equal(g.first_id,np.r_[last,g.last_id.to_numpy()[:-1]]+1)
    np.testing.assert_array_equal(g.trades,g.last_id-g.first_id+1)
    assert g.trades.gt(0).all()
    g['t'] = g.open_ms + STEP
    g['volume'] = g.sats/1e8
    g['buy'] = g.buy_sats/1e8
    align(b.iloc[:-4],g)
    known = cached.dropna(subset=['buy'])
    np.testing.assert_allclose(g.set_index('t').buy.loc[known.t],known.buy,rtol=0,atol=1e-8)
    rubik = json.loads((HERE/'okx-rubik.json').read_text())
    assert rubik['code']=='0'
    tail = np.array(rubik['data'][::-1],float)
    # Each contract is 0.01 BTC. Rubik reports open, sell lots, buy lots.
    np.testing.assert_array_equal(tail[:,0]+STEP,b.t.iloc[-len(tail):])
    np.testing.assert_allclose(tail[:,1:].sum(1)*.01,b.volume.iloc[-len(tail):],rtol=0,atol=1e-8)
    np.testing.assert_allclose(tail[:-4,2]*.01,g.buy.iloc[-(len(tail)-4):],rtol=0,atol=1e-8)
    return np.r_[g.buy,tail[-4:,2]*.01]


def bn_extra(b, cached):
    raw = json.loads(gzip.decompress((V23/'onset/box/inputs/raw.json.gz').read_bytes()))
    url = ('https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m'
           '&startTime=1798720200000&endTime=1798820399999&limit=334')
    x = np.array(json.loads(raw[url]),float)
    np.testing.assert_array_equal(x[:,6]+1,x[:,0]+STEP)
    five = pd.DataFrame(x[:,1:6],columns=F)
    five['t'] = x[:,0]+STEP
    align(b.iloc[len(cached):],five)
    minutes = np.vstack([np.array(json.loads(raw[k]),float) for k in sorted(raw)
                         if 'interval=1m&' in k and 'fapi.binance.com' in k])
    minutes = minutes[np.argsort(minutes[:,0])]
    np.testing.assert_array_equal(minutes[:,0],np.arange(1798720200000-15*60000,STOP,60000))
    np.testing.assert_allclose(minutes[:,9].reshape(-1,5).sum(1),
                               np.r_[cached.buy.iloc[-3:],x[:,9]],atol=1e-8,rtol=0)
    return np.r_[cached.buy,x[:,9]]


def buys(venue,b):
    """Return same-length BTC buys (two pre-test OKX anomalies are NaN)."""
    if venue not in ('bn','okx') or not __debug__:
        raise ValueError('Use bn or okx and enable assertions')
    np.testing.assert_array_equal(b.t,np.arange(FIRST+STEP,STOP+STEP,STEP))
    hist,last = historical(venue,b.iloc[:N])
    cached = pd.read_csv(V23/f'd8/flow/inputs/{venue}.csv.gz',float_precision='round_trip')
    align(b.iloc[N:N+len(cached)],cached)
    extra = bn_extra(b.iloc[N:],cached) if venue=='bn' else okx_extra(b.iloc[N:],cached,last)
    assert np.isfinite(extra).all()
    out = np.r_[hist,extra]
    assert (np.isnan(out)|((out>=0)&(out<=b.volume.to_numpy()+1e-8))).all()
    return out


if __name__=='__main__':
    sys.path.insert(0,str(V23/'onset/box'))
    from lock import bars
    for venue in ('bn','okx'):
        b = bars(venue)
        values = buys(venue,b)
        print(venue,len(values),'valid',np.isfinite(values).sum(),'bad',b.t[np.isnan(values)].tolist())
