"""Download and reconcile BTCUSDT linear perpetual candles and paid rates."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import time
from urllib.parse import urlencode

import numpy as np
import pandas as pd

STEP = 300_000
SLOT = STEP*96
DAY = STEP*288
BEGIN = 1633046400000  # 2021-10-01
END = 1797379200000    # 2026-12-16
MARKET = "https://api.bybit.com/v5/market/"
SYMBOL = "BTCUSDT"


def fetch(job):
    cache,kind,start,stop,step = job
    params = dict(category="linear",symbol=SYMBOL)
    n = (stop-start)//step
    if kind=="rates":
        url = MARKET+"funding/history?"+urlencode(dict(**params,startTime=start,endTime=stop-1,limit=n))
    else:
        url = MARKET+"kline?"+urlencode(dict(**params,interval=int(kind),start=start,end=stop-1,limit=n))
    path = cache/f"{kind}-{start}-{stop}.json"
    for attempt in range(5):
        try:
            if path.is_file():
                payload = path.read_bytes()
            else:
                raw = subprocess.check_output(["curl","-fsS","--max-time","35",url])
                obj = json.loads(raw)
                if obj["retCode"]!=0:
                    raise ValueError(obj["retMsg"])
                result = obj["result"]
                assert result["category"]=="linear"
                rows = result["list"]
                if kind=="rates":
                    assert all(r["symbol"]==SYMBOL for r in rows)
                else:
                    assert result["symbol"]==SYMBOL
                # Ignore response time. Pin the entire ordered, unmodified result list.
                payload = json.dumps(rows,sort_keys=True,separators=(",",":")).encode()
                path.write_bytes(payload)
                time.sleep(.15)
            records = json.loads(payload)
            if kind=="rates":
                table = [[r["fundingRateTimestamp"],r["fundingRate"]] for r in records]
            else:
                table = [r[:6] for r in records]
            return table,dict(url=url,rows=len(records),sha256=hashlib.sha256(payload).hexdigest())
        except (ValueError,subprocess.CalledProcessError,KeyError) as exc:
            if attempt==4:
                raise RuntimeError(url) from exc
            time.sleep(2**attempt)


def retrieve(cache):
    cache.mkdir(exist_ok=True,parents=True)
    jobs = []
    for kind,step,limit in (("rates",SLOT,192),("240",48*STEP,960),("5",STEP,960)):
        end = END+SLOT if kind=="rates" else END
        for start in range(BEGIN,end,step*limit):
            jobs.append((cache,kind,start,min(end,start+step*limit),step))
    source,rows = [],{"rates":[],"240":[],"5":[]}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for job,(data,ref) in zip(jobs,pool.map(fetch,jobs)):
            rows[job[1]].extend(data)
            source.append(ref)
            if len(source)%50==0 or len(source)==len(jobs):
                print(len(source),"/",len(jobs),flush=True)
    frames = {}
    for kind,data in rows.items():
        df = pd.DataFrame(data,columns=["t","rate"] if kind=="rates" else list("tohlcv"))
        df.t = df.t.astype("int64")
        s = {"rates":SLOT,"5":STEP,"240":STEP*48}[kind]
        end = END+SLOT if kind=="rates" else END
        df = df.sort_values("t").reset_index(drop=True)
        np.testing.assert_array_equal(df.t,np.arange(BEGIN,end,s))
        values = df.drop(columns="t").to_numpy(float)
        assert np.isfinite(values).all()
        if kind!="rates":
            o,h,l,c,v = values.T
            assert ((l>0)&(l<=np.minimum(o,c))&(h>=np.maximum(o,c))&(v>=0)).all()
        frames[kind] = values
    return frames,pd.DataFrame(source)


def build(cache,output):
    frames,refs = retrieve(cache)
    bars = frames["5"]
    o,h,l,c,v = bars.reshape(-1,48,5).transpose(2,0,1)
    actual = np.column_stack([o[:,0],h.max(1),l.min(1),c[:,-1],v.sum(1)])
    np.testing.assert_array_equal(actual[:,:4],frames["240"][:,:4])
    diff = np.flatnonzero(abs(actual[:,4]-frames["240"][:,4])>1e-6)
    audit = pd.DataFrame(dict(t=BEGIN+diff*48*STEP,vol_5m=actual[diff,4],vol_4h=frames["240"][diff,4]))
    # The published warm-up volumes disagree, but the prices agree for every bar.
    assert len(audit)==394 and (audit.t<1640995200000).all()
    rates = pd.DataFrame(dict(t=np.arange(BEGIN,END+SLOT,SLOT),rate=frames["rates"][:,0]))
    output.mkdir(parents=True)
    np.savez_compressed(output/"bybit.npz",ohlcv=bars)
    rates.to_csv(output/"funding.csv",index=False)
    refs.to_csv(output/"sources.csv",index=False)
    audit.to_csv(output/"volume.csv",index=False,float_format="%.6f")
    print(len(bars),"candles,",int((bars[:,4]==0).sum()),"zero-volume,",len(actual),"checks,",len(rates),"rates")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--cache",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError("Enable assertions")
    build(args.cache,args.output)
