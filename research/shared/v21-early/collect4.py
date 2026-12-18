"""Pin early Binance BTCUSDT perpetual candles via public historical interfaces."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"v21-trend"))
from collect import public

ORIGIN = 1568505600000  # 2019-09-15
START = 1572566400000   # 2019-11-01
SHIFT = 1577836800000   # 2020-01-01
END = 1583020800000     # 2020-03-01
STEP = 300000
SLOT = 96*STEP
DAY = 288*STEP


def fetch(job):
    cache,mins,lo,hi = job
    records = []
    key = f"bars-{mins}-{lo}"
    rows = public(cache,records,key,
                  f"klines?symbol=BTCUSDT&interval={mins}m&startTime={lo}&endTime={hi-1}&limit=1000")
    return np.array([r[:7] for r in rows],dtype=float),records[0]


def download(cache):
    cache.mkdir(parents=True,exist_ok=True)
    sources = []
    frames = []
    for m in (5,15):
        step = STEP*m//5
        limit = SHIFT+2*DAY
        batch = 960*step
        jobs = [(cache,m,t,min(t+batch,limit)) for t in range(ORIGIN,limit,batch)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            data,refs = zip(*pool.map(fetch,jobs))
        a = np.vstack(data)
        sources.extend(refs)
        np.testing.assert_array_equal(a[:,0],np.arange(ORIGIN,limit,step))
        np.testing.assert_array_equal(a[:,6],a[:,0]+step-1)
        frames.append(a[:,1:6])
    x,y = frames
    o,h,l,c,v = x.reshape(-1,3,5).transpose(2,0,1)
    agg = np.column_stack((o[:,0],h.max(1),l.min(1),c[:,-1],v.sum(1)))
    # Verify the sole discrepancy in the warmup against a third resolution.
    bad = np.flatnonzero((np.abs(y-agg)>1e-7).any(1))
    when = 1569351600000
    np.testing.assert_array_equal(ORIGIN+bad*3*STEP,[when])
    minutes = public(cache,sources,"minute-check",
        f"klines?symbol=BTCUSDT&interval=1m&startTime={when}&endTime={when+3*STEP-1}&limit=15")
    a = np.array([r[:7] for r in minutes],dtype=float)
    np.testing.assert_array_equal(a[:,0],when+np.arange(15)*60000)
    np.testing.assert_array_equal(a[:,6],a[:,0]+59999)
    b = a[:,1:6].reshape(3,5,5)
    five = np.column_stack((b[:,0,0],b[:,:,1].max(1),b[:,:,2].min(1),b[:,-1,3],b[:,:,4].sum(1)))
    k = 3*int(bad[0])
    original = x[k:k+3]
    np.testing.assert_array_equal(y[bad[0]],original[1])
    np.testing.assert_array_equal(original[1],a[7,1:6])
    np.testing.assert_allclose(original[[0,2]],five[[0,2]],atol=1e-7,rtol=0)
    audit = pd.DataFrame(np.vstack([original,five,y[bad]]),columns=list("ohlcv"))
    audit.insert(0,"t",when+np.array([0,1,2,0,1,2,0])*STEP)
    audit.insert(0,"source",["5m"]*3+["1m_to_5m"]*3+["15m"])
    assert np.isfinite(x).all() and (x[:,4]>0).all()
    assert (x[:,2]<=np.minimum(x[:,0],x[:,3])).all() and (x[:,1]>=np.maximum(x[:,0],x[:,3])).all()
    np.testing.assert_allclose(x[:,:4]*100,(x[:,:4]*100).round(),atol=1e-6,rtol=0)
    with np.load(HERE.parent/"v21-team/inputs/early.npz") as bank:
        np.testing.assert_allclose(x[-576:],bank["ohlcv"][:576],atol=1e-7,rtol=0)
    grid = np.arange(START,END+SLOT,SLOT)
    fees = pd.DataFrame(public(cache,sources,"settlement",
        f"fundingRate?symbol=BTCUSDT&startTime={START-60000}&endTime={END+60000}&limit=1000"))
    assert fees.symbol.eq("BTCUSDT").all() and len(grid)==len(fees)
    assert abs(grid-fees.fundingTime).max()<60000
    table = pd.DataFrame(dict(t=grid,rate=fees.fundingRate.astype(float),
                            mark=pd.to_numeric(fees.markPrice.mask(fees.markPrice==""))))
    old = pd.read_csv(HERE.parent/"v21-team/inputs/funding.csv").iloc[0]
    assert old.t==grid[-1] and old.rate==table.rate.iat[-1]
    return x[:-576],table,pd.DataFrame(sources),audit


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    bars,fees,sources,audit = download(args.cache)
    args.output.mkdir(parents=True)
    np.savez_compressed(args.output/"early.npz",ohlcv=bars)
    fees.to_csv(args.output/"funding.csv",index=False)
    sources.to_csv(args.output/"sources.csv",index=False)
    audit.to_csv(args.output/"reconciliation.csv",index=False,float_format="%.12g")
    print(len(bars),"bars,",sum(bars[:,4]==0),"zero-volume bars,",len(fees),"rates")
