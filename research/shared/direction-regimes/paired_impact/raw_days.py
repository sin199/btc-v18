"""Reconstruct every trade second of the first observed UTC day of each month."""
from concurrent.futures import ProcessPoolExecutor,as_completed
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZipFile
import gzip
import json
import shutil
import subprocess
import sys
import numpy as np
import pandas as pd
from spot.source import filename
from .base import cohort,seconds_by_day,OLD,previous,check,save
from .readers import cash_day


def plan():
    previous("days.csv","tape.csv")
    d = pd.read_csv(OLD/"days.csv").set_index("date")
    first = {}
    for day in sorted(seconds_by_day(cohort().t.unique())):
        first.setdefault(day[:7],day)
    check(len(first)==36,"sample size")
    for day in first.values():
        for venue,prefix in [("spot","spot"),("perp","futures/um")]:
            url = ("https://data.binance.vision/data/"+prefix+"/daily/trades/BTCUSDT/"
                   "BTCUSDT-trades-"+day+".zip")
            if venue=="perp":
                check(url==d.at[day,"url"],"trade URL")
            yield day,venue,url,d.at[day,"sha256"] if venue=="perp" else ""


def get(url):
    check(url.startswith("https://data.binance.vision/data/") and ".." not in url,"archive host")
    return subprocess.check_output(["curl","--silent","--show-error","--fail","--location",
                                    "--proto","=https","--retry","4","--retry-delay","1",
                                    "--max-time","180",url])


def one(day,venue,url,pin,binary,cache):
    path = cache/(venue+day+".npz")
    if path.exists():
        with np.load(path,allow_pickle=False) as z:
            data,meta = z["data"],json.loads(str(z["meta"]))
        check(meta["url"]==url and meta["day"]==day and meta["venue"]==venue and
              (not pin or pin==meta["sha256"]) and sha256(data.tobytes()).hexdigest()==meta["series"],
              "cache verification")
        return meta
    h,name = get(url+".CHECKSUM").decode().split()
    check(url.endswith("/"+name.lstrip("*")) and (not pin or pin==h),"digest pin "+url)
    blob = get(url)
    check(sha256(blob).hexdigest()==h,"ZIP digest")
    epoch = pd.Timestamp(day,tz="UTC").value//1000000
    with ZipFile(BytesIO(blob)) as z, TemporaryFile() as output:
        check(z.namelist()==[url.split("/")[-1][:-3]+"csv"],"trade ZIP member")
        with z.open(z.namelist()[0]) as member, subprocess.Popen(
                [str(binary.resolve()),venue,str(epoch)],stdin=subprocess.PIPE,
                stdout=output,stderr=subprocess.PIPE) as proc:
            try:
                with proc.stdin:
                    shutil.copyfileobj(member,proc.stdin,1024**2)
            except BrokenPipeError:
                pass
            status = proc.stderr.read().decode()
            check(proc.wait()==0,(day,venue,status[:180]))
        n,jumps,unit,ties = map(int,status.split())
        output.seek(0)
        data = np.fromfile(output,dtype=np.int64).reshape(86400,7).astype("<i8")
    check(n==data[:,6].sum(),"record count")
    meta = dict(day=day,venue=venue,url=url,sha256=h,bytes=len(blob),rows=n,unit=unit,gaps=jumps,
                tied_times=ties,series=sha256(data.tobytes()).hexdigest())
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as dest:
        np.savez_compressed(dest,data=data,meta=json.dumps(meta,sort_keys=True))
    tmp.replace(path)
    return meta


def acquire(binary,cache,manifest):
    cache.mkdir(exist_ok=True,parents=True)
    out = {}
    failures = []
    with ProcessPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(one,*row,binary,cache):i for i,row in enumerate(plan())}
        for i,j in enumerate(as_completed(jobs),1):
            try:
                out[jobs[j]] = j.result()
            except Exception as e:
                failures.append((jobs[j],str(e)[:200]))
                print(failures[-1],flush=True)
            if i%8==0:
                print(i,"of",len(jobs),"files",len(failures),"errors",flush=True)
    check(not failures,failures)
    save(pd.DataFrame([out[i] for i in sorted(out)]),manifest)


def compare(cache,manifest,spot,archives,feed,dest):
    z = pd.read_csv(archives).set_index("day")
    slots = seconds_by_day(cohort().t.unique())
    daily = pd.read_csv(OLD/"tape.csv").set_index("date")
    with gzip.open(feed/"paired.npy.gz","rb") as h:
        a = np.load(h,allow_pickle=False)
    records=[]
    for r,expected in zip(pd.read_csv(manifest).itertuples(),plan(),strict=True):
        check((r.day,r.venue,r.url)==expected[:3] and (not expected[3] or r.sha256==expected[3]),"plan")
        with np.load(cache/(r.venue+r.day+".npz"),allow_pickle=False) as f:
            values = f["data"]
            check(sha256(values.tobytes()).hexdigest()==r.series and
                  json.loads(str(f["meta"]))["sha256"]==r.sha256,"raw source")
        dif,missing = None,None
        if r.venue=="spot":
            bars,_,_ = cash_day(spot/filename(r.day),r.day,z.at[r.day,"sha256"],z.at[r.day,"size"])
            dif = int((values!=bars).any(1).sum())
            missing = int((bars[:,6]<0).sum())
        else:
            check(daily.at[r.day,"records"]==r.rows and daily.at[r.day,"jumps"]==r.gaps,
                  "prior futures counts")
        code = int(r.venue=="spot")
        left = np.vstack([values[lo:hi] for _,lo,hi,_ in slots[r.day]])
        right = np.vstack([a[i,pos:pos+hi-lo,code] for i,lo,hi,pos in slots[r.day]])
        records.append(dict(day=r.day,venue=r.venue,whole_spot_diff=dif,whole_spot_missing=missing,
                            requested=len(left),different=(left!=right).any(1).sum(),
                            ohlc=(left[:,:4]!=right[:,:4]).any(1).sum(),
                            amount=(left[:,4:6]!=right[:,4:6]).any(1).sum(),
                            count=(left[:,6]!=right[:,6]).sum()))
    v = pd.DataFrame(records)
    save(v,dest)
    print(v.groupby("venue").sum(numeric_only=True))


if __name__=="__main__":
    {"acquire":acquire,"compare":compare}[sys.argv[1]](*map(Path,sys.argv[2:]))
