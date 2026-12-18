"""Extend the BTCUSDT linear perpetual tape backwards, checking overlapping data."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/"v21-funding"
sys.path.insert(0,str(PREVIOUS))
from bybit5 import BEGIN, DAY, STEP, SLOT, fetch

ORIGIN = 1585699200000  # 2020-04-01 00:00 UTC
EARLY = 1590969600000   # 2020-06-01 00:00 UTC
STOP = BEGIN+2*DAY     # overlap first two days of the R5 archive


def retrieve(cache):
    cache.mkdir(exist_ok=True,parents=True)
    jobs = []
    for kind,step,batch in [("rates",SLOT,192),("240",48*STEP,960),("5",STEP,960)]:
        for t in range(ORIGIN,STOP,batch*step):
            jobs.append((cache,kind,t,min(t+step*batch,STOP),step))
    refs,parts = [],{"rates":[],"240":[],"5":[]}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for job,(rows,record) in zip(jobs,pool.map(fetch,jobs)):
            refs.append(record)
            parts[job[1]].extend(rows)
            if len(refs)%50==0:
                print(len(refs),"/",len(jobs),flush=True)
    arrays = {}
    for key,rows in parts.items():
        x = np.array(rows,dtype=float)
        x = x[x[:,0].argsort()]
        step = {"5":STEP,"240":STEP*48,"rates":SLOT}[key]
        np.testing.assert_array_equal(x[:,0],np.arange(ORIGIN,STOP,step))
        assert np.isfinite(x).all()
        arrays[key] = x[:,1:]
    return arrays,pd.DataFrame(refs)


def build(cache,output):
    series,refs = retrieve(cache)
    x = series["5"]
    prices = x[:,:4]
    assert (prices>0).all() and (x[:,4]>=0).all()
    assert (x[:,1]>=np.maximum(x[:,0],x[:,3])).all()
    assert (x[:,2]<=np.minimum(x[:,0],x[:,3])).all()
    rates = series["rates"][:,0]
    with np.load(PREVIOUS/"inputs/bybit.npz") as z:
        np.testing.assert_array_equal(x[-576:],z["ohlcv"][:576])
    old = pd.read_csv(PREVIOUS/"inputs/funding.csv",float_precision="round_trip")
    np.testing.assert_array_equal(rates[-6:],old.rate.iloc[:6])
    o,h,l,c,v = x.reshape(-1,48,5).transpose(2,0,1)
    summary = np.column_stack((o[:,0],h.max(1),l.min(1),c[:,-1],v.sum(1)))
    alternate = series["240"]
    np.testing.assert_array_equal(summary[:,:3],alternate[:,:3])
    changes = np.flatnonzero(summary[:,3]!=alternate[:,3])
    assert len(changes)==50
    # Cross-check the final minute of the affected historical four-hour bars.
    times = ORIGIN+(changes+1)*48*STEP-60000
    jobs = [(cache,"1",int(t),int(t)+60000,60000) for t in times]
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows,sources = zip(*pool.map(fetch,jobs))
    minute = np.asarray(rows,float)[:,0,:]
    np.testing.assert_array_equal(minute[:,0],times)
    refs = pd.concat([refs,pd.DataFrame(sources)],ignore_index=True)
    audit = pd.DataFrame(dict(end=times+60000,five=summary[changes,3],four=alternate[changes,3],
                              minute=minute[:,4]))
    print("1m agrees with 5m",audit.minute.eq(audit.five).sum(),
          "with 4h",audit.minute.eq(audit.four).sum())
    idx = np.flatnonzero(abs(summary[:,4]-alternate[:,4])>1e-6)
    volumes = pd.DataFrame(dict(t=ORIGIN+idx*48*STEP,vol_5m=summary[idx,4],vol_4h=alternate[idx,4]))
    table = pd.DataFrame(dict(t=np.arange(ORIGIN,BEGIN,SLOT),rate=rates[:-6]))
    output.mkdir(parents=True)
    np.savez_compressed(output/"bybit.npz",ohlcv=x[:-576])
    table.to_csv(output/"funding.csv",index=False)
    audit.to_csv(output/"closes.csv",index=False)
    refs.to_csv(output/"sources.csv",index=False)
    volumes.to_csv(output/"volume.csv",index=False,float_format="%.6f")
    print(len(refs),"requests",len(x)-576,"new candles",len(table),"rates",len(idx),"volume differences")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError("Enable assertions")
    build(args.cache,args.output)
