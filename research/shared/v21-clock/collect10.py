"""Freeze a three-day public UTC extension, keeping the overlap for cross-checks."""
from argparse import ArgumentParser
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"v21-consensus"))
from market6 import DAY, SLOT, STEP, END, venue_data

STOP = END+3*DAY
FIRST = END-12*STEP
BN = "https://fapi.binance.com/fapi/v1/"
BY = "https://api.bybit.com/v5/market/"
URLS = {
    "bn5":BN+f"klines?symbol=BTCUSDT&interval=5m&startTime={FIRST}&endTime={STOP-1}&limit=1000",
    "bn8":BN+f"fundingRate?symbol=BTCUSDT&startTime={END-SLOT}&endTime={STOP+1000}&limit=100",
    "by5":BY+f"kline?category=linear&symbol=BTCUSDT&interval=5&start={FIRST}&end={STOP-1}&limit=1000",
    "by8":BY+f"funding/history?category=linear&symbol=BTCUSDT&startTime={END-SLOT}&endTime={STOP+1000}&limit=100"
}


def fetch(folder):
    folder.mkdir(parents=True)
    manifest = []
    for key,url in URLS.items():
        raw = subprocess.check_output(["curl","-fsS","--retry","2","--max-time","35",url])
        rows = json.loads(raw)
        if key.startswith("by"):
            assert rows["retCode"]==0 and rows["result"]["category"]=="linear"
            if key=="by5":
                assert rows["result"]["symbol"]=="BTCUSDT"
            rows = rows["result"]["list"]
        payload = json.dumps(rows,sort_keys=True,separators=(",",":")).encode()
        with (folder/(key+".json.gz")).open("xb") as f:
            f.write(gzip.compress(payload,mtime=0))
        manifest.append(dict(key=key,url=url,rows=len(rows),sha256=hashlib.sha256(payload).hexdigest()))
        print(key,len(rows),flush=True)
    pd.DataFrame(manifest).to_csv(folder/"sources.csv",index=False,mode="x")


def extend(markets,folder):
    manifest = pd.read_csv(folder/"sources.csv").set_index("key")
    assert manifest.url.to_dict()==URLS and manifest.index.is_unique
    raw = {}
    for k in URLS:
        payload = gzip.decompress((folder/(k+".json.gz")).read_bytes())
        assert hashlib.sha256(payload).hexdigest()==manifest.at[k,"sha256"]
        raw[k] = json.loads(payload)
        assert len(raw[k])==manifest.at[k,"rows"]
    out = {}
    for venue,(old,slots) in markets.items():
        rows = raw[venue+"5"]
        if venue=="bn":
            assert all(r[6]+1==r[0]+STEP for r in rows)
        bars = pd.DataFrame([r[:6] for r in rows],columns=list("tohlcv"),dtype=float)
        bars["t"] = bars.t.astype("int64")
        bars = bars.sort_values("t",ignore_index=True)
        np.testing.assert_array_equal(bars.t,np.arange(FIRST,STOP,STEP))
        assert np.isfinite(bars).all().all() and (bars.v>0).all()
        assert ((bars.l>0)&(bars.l<=bars[["o","c"]].min(axis=1))&
                (bars.h>=bars[["o","c"]].max(axis=1))).all()
        np.testing.assert_allclose(bars.iloc[:12],old.iloc[-12:],atol=1e-8,rtol=0)
        paid = slots.copy()
        records = raw[venue+"8"]
        timestamp = "fundingTime" if venue=="bn" else "fundingRateTimestamp"
        for expected,r in zip(range(END-SLOT,STOP+1,SLOT),
                              sorted(records,key=lambda x:int(x[timestamp])),strict=True):
            assert r["symbol"]=="BTCUSDT" and abs(int(r[timestamp])-expected)<=1000
            rate = float(r["fundingRate"])
            assert np.isfinite(rate)
            if expected<=END:
                assert paid[expected][0]==rate
                continue
            if venue=="bn":
                mark,source = float(r["markPrice"]),"reported"
            else:
                mark,source = bars.c.iat[(expected-FIRST)//STEP-1],"perp_close"
            assert 0<mark<np.inf
            paid[expected] = (rate,mark,source)
        out[venue] = pd.concat([old,bars.iloc[12:]],ignore_index=True),paid
    return out


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args = parser.parse_args()
    fetch(args.folder)
    extend(venue_data("main"),args.folder)
    print("Both overlaps and full windows verified")
