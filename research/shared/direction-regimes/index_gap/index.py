"""Download and decode official USD-M BTCUSDT index minutes with a fixed integer scale."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from market import fetch
from onset_clock.source import raw
from .base import START, END, M, check, verify, digest, save, dump

URL="https://data.binance.vision/data/futures/um/monthly/indexPriceKlines/BTCUSDT/1m/"
PERIODS=pd.date_range("2021-12-01","2026-12-01",freq="MS",tz="UTC")


def get(cache,month):
    name=f"BTCUSDT-1m-{month}.zip"
    p=cache/name
    key=cache/(name+".CHECKSUM")
    for dst in (key,p):
        if not dst.exists():
            buf=fetch(URL+dst.name)
            with dst.open("xb") as f:
                f.write(buf)
    sha,filename=key.read_text().split()
    check(filename.lstrip("*")==name and digest(p)==sha,month+" SHA-256")
    return p,sha


def run(cache,output,report):
    verify("DESIGN")
    check(not output.exists() and not report.exists(),"new output paths required")
    cache.mkdir(parents=True,exist_ok=True)
    months=PERIODS[:-1].strftime("%Y-%m")
    with ThreadPoolExecutor(4) as pool:
        files=list(pool.map(lambda month:get(cache,month),months))
    data=np.zeros((END-START)//M,dtype="<i8")
    records=[]
    for i,(p,h) in enumerate(files):
        m=months[i]
        left,right=(q.value//10**6 for q in PERIODS[i:i+2])
        a=raw(p)
        check(a.shape[1]==12,m+" schema")
        t=a[0].to_numpy(dtype=np.int64)
        check(t[0]>=left and t[-1]<right and (t%M==0).all() and (np.diff(t)>0).all(),m)
        rates=a[[1,2,3,4]].to_numpy()
        check(np.all(np.isfinite(rates)) and (rates>0).all() and
              (rates[:,1]>=rates.max(axis=1)).all() and (rates[:,2]<=rates.min(axis=1)).all(),m+" prices")
        cents=rates[:,3]*1e8
        check(np.max(abs(cents-np.rint(cents)))<.01,m+" index precision")
        missing=(right-left)//M-len(t)
        partial=(a[6].to_numpy()!=t+M-1)|(a[8].to_numpy()<=0)
        keep=~partial
        data[(t[keep]-START)//M]=np.rint(cents[keep]).astype(np.int64)
        records.append(dict(month=m,url=URL+p.name,sha256=h,bytes=p.stat().st_size,rows=len(t),
                            absent=missing,invalid=int(partial.sum()),below60=int((a[8]<60).sum())))
    with output.open("xb") as f:
        np.save(f,data,allow_pickle=False)
    report.mkdir()
    r=pd.DataFrame(records)
    save(r,report/"months.csv")
    check((data==0).sum()==r.absent.sum()+r.invalid.sum(),"gap accounting")
    result=dict(months=len(r),rows=int(r.rows.sum()),absent=int(r.absent.sum()),invalid=int(r.invalid.sum()),
                below60=int(r.below60.sum()),minutes=len(data),bytes=int(r.bytes.sum()),
                close_1e8=digest(output),start=START,end=END)
    dump(result,report/"facts.json")
    print(result)


def read(path,report):
    check(digest(path)==json.loads((report/"facts.json").read_text())["close_1e8"],"index values changed")
    a=np.load(path,mmap_mode="r",allow_pickle=False)
    check(a.dtype==np.dtype("<i8") and a.shape==((END-START)//M,),"integer close vector")
    return a


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
