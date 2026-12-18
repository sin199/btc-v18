"""Extend the V21 futures tape backwards. No private exchange endpoints."""
from concurrent.futures import ThreadPoolExecutor
from argparse import ArgumentParser
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"v21-trend"))
from collect import F,H,fetch,public

BEGIN,START,STOP = 1577836800000,1583020800000,1640995200000


def collect(cache,out):
    cache.mkdir(parents=True,exist_ok=True)
    tasks = [(cache,name,month) for name,start in (("5m","2020-01"),("fundingRate","2020-03"))
             for month in pd.period_range(start,"2021-12",freq="M")]
    sources = []
    parts = {"5m":[],"fundingRate":[]}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name,rows,source in pool.map(fetch,tasks):
            sources.append(source)
            parts[name].append(rows)
    bars = pd.concat(parts["5m"],ignore_index=True)
    np.testing.assert_array_equal(bars.t, np.arange(BEGIN,STOP,F))
    # Reconcile all ten months that overlap the archived V21 input before joining.
    with np.load(HERE.parent/"v21-trend/inputs/candles.npz") as raw:
        same = bars.query("t>=1614556800000").drop(columns="t").to_numpy()
        np.testing.assert_array_equal(same,raw["perp"][:len(same)])
    rates = pd.concat(parts["fundingRate"],ignore_index=True)
    grid = np.arange(START,STOP,8*H)
    assert len(rates)==len(grid) and abs(rates.t-grid).max()<60000
    api = []
    for t in range(START,STOP,8*H*900):
        hi = min(t+8*H*900,STOP)
        api += public(cache,sources,f"check-{t}",f"fundingRate?symbol=BTCUSDT&startTime={t-60000}&endTime={hi-60001}&limit=1000")
    api = pd.DataFrame(api)
    assert len(api)==len(grid) and abs(api.fundingTime-grid).max()<60000
    np.testing.assert_allclose(rates.rate,api.fundingRate.astype(float),rtol=0,atol=1e-12)
    rates["t"] = grid
    rates["mark"] = pd.to_numeric(api.markPrice.mask(api.markPrice==""))
    out.mkdir(parents=True)
    # The ten-month overlap already exists in the other archive.
    np.savez_compressed(out/"early.npz",ohlcv=bars.query("t<1614556800000")[list("ohlcv")].to_numpy())
    rates.to_csv(out/"funding.csv",index=False)
    pd.DataFrame(sources).to_csv(out/"sources.csv",index=False)
    print("bars",len(bars),"overlap",len(same),"zero volume",(bars.v==0).sum(),
          "settlements",len(grid),"missing marks",rates.mark.isna().sum())


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    collect(args.cache,args.output)
