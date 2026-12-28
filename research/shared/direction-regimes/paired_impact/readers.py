"""Extract only T..T+79 for the paired models. No direction results or receipt prices are loaded."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import gzip
import json
import sys
import numpy as np
import pandas as pd

from premium.tape import read,seconds
from onset_clock.tape import items
from spot.source import filename,BASE
from .base import (M,START,SEC,DAY,RECENT,OLD,check,save,dump,digest,previous,
                   cohort,inputs,seconds_by_day)


def units(series,scale):
    a = np.asarray(series)*scale
    check(np.isfinite(a).all() and np.all(np.abs(a-np.rint(a))<0.005),"unexpected tick")
    return np.rint(a).astype(np.int64)


def cash_day(file,day,expected,size):
    start = pd.Timestamp(day,tz="UTC").value//10**6
    h,name = file.with_suffix(".zip.CHECKSUM").read_text().split()
    check(file.name==filename(day)==name.lstrip("*") and file.stat().st_size==int(size) and
          digest(file)==expected==h,"spot pin "+day)
    with ZipFile(file) as z:
        check(z.namelist()==[file.stem+".csv"],"zip member")
        with z.open(z.namelist()[0]) as f:
            header = int(not f.read(1).isdigit())
    data = pd.read_csv(file,header=None,skiprows=header,usecols=[0,1,2,3,4,5,6,8,9],
                       dtype={0:"int64",6:"int64",8:"int64"})
    step = 10**6 if data[0].iloc[0]>10**15 else 1000
    at = data[0].to_numpy()
    j = at//step-start//SEC
    check(len(j)<=86400 and j[0]>=0 and j[-1]<86400 and (np.diff(j)>0).all() and
          (at%step==0).all() and np.array_equal(at+step-1,data[6]),day+" timestamps")
    quality = np.all(np.isfinite(data),axis=1)
    v = data.loc[quality]
    result = np.full((86400,7),-1,dtype=np.int64)
    px = units(v[[1,2,3,4]],100)
    qty = units(v[[5,9]],10**8)
    n = v[8].to_numpy()
    check(np.all((qty[:,0]>0)==(n>0)) and np.all((qty[:,1]>=0)&(qty[:,1]<=qty[:,0])),
          "cash volume")
    px[n==0] = 0
    check(np.all(px[n>0]>0) and np.all(px[:,1]==px.max(1)) and np.all(px[:,2]==px.min(1)),
          "cash OHLC")
    result[j[quality]] = np.c_[px,qty,n]
    return result,step,len(j)


def selected(job):
    cache,raw,header,files,slots = job
    d = header["day"]
    check(header["url"]==BASE+filename(d),"cash URL")
    if header["status"]=="ok":
        bars,step,total = cash_day(cache/filename(d),d,header["sha256"],header["size"])
    else:
        bars,step,total = (np.full((86400,7),-1,dtype=np.int64),0,0)
    perp,meta = read(raw,files)
    loc = seconds(files[3])
    offsets = np.concatenate([np.arange(a,b) for _,a,b,_ in slots])
    k = loc.searchsorted(offsets)
    np.testing.assert_array_equal(loc[k],offsets)
    segment = perp[k]
    p = np.c_[segment[:,1:5],segment[:,5]+segment[:,6],segment[:,5],segment[:,7]]
    v = np.stack((p,bars[offsets]),axis=1)
    detail = dict(day=d,seconds=len(offsets),spot_rows=total,spot_step=step,
                  seconds_missing=(v[:,1,6]<0).sum(),perp_prints=p[:,6].sum(),
                  spot_prints=v[:,1,6].clip(0).sum(),perp_hash=meta["seconds_sha"],
                  slice_sha=sha256(v.astype("<i8").tobytes()).hexdigest())
    return v,detail


def check_minutes(x,t,p,s,dest):
    out = pd.DataFrame(dict(t=t))
    j = (t-START)//M
    for m,(name,book) in enumerate([("perp",p),("spot",s)]):
        a = x[:,:60,m,:]
        observed = a[:,:,6]>0
        usable = observed.any(1) & (a[:,:,6]>=0).all(1) & (book[j,4]>0)
        row = np.arange(len(j))
        first,last = observed.argmax(1),59-observed[:,::-1].argmax(1)
        low = np.where(observed,a[:,:,2],np.iinfo(np.int64).max).min(1)
        r = np.c_[a[row,first,0],a[:,:,1].max(1),low,a[row,last,3],a[:,:,4:7].sum(1)]
        same = r==book[j]
        out[name+"_available"] = usable
        for label,sl in [("px",slice(0,4)),("volume",slice(4,6)),("count",slice(6,7))]:
            out[name+"_"+label] = usable & ~same[:,sl].all(1)
    save(out,dest/"minutes.csv.gz")
    return out.drop(columns="t").sum().astype(int).to_dict()


def save_window(p,t,dest):
    i = (t-START)//M
    z = pd.DataFrame({"t":t,"close":p[i,3],"before1":p[i-1,3],
                      "before15":p[i-15,3],"before60":p[i-60,3]})
    z["minute_ok"] = (z.iloc[:,1:]>0).all(axis=1)&(p[i,4]>0)
    save(z,dest/"history.csv")
    # Only historical data that can mature before the final training cutoff is exported.
    k = i[t+37*M<=RECENT-DAY]
    f = pd.DataFrame({"t":START+k*M,"active":(p[k[:,None]+np.arange(37),4]>0).all(axis=1)})
    for n in [3,6,33,36]:
        f["open"+str(n)] = p[k+n,0]
    save(f,dest/"past.csv")


def run(cache,raw,folder,manifest,dest):
    previous("days.csv","tape.csv")
    t = cohort().t.unique()
    p,s = inputs(folder)
    plan = seconds_by_day(t)
    cash = pd.read_csv(manifest,keep_default_na=False).set_index("day",drop=False)
    check(cash.index.tolist()==list(plan) and len(cash)==896,"archives")
    dates = {item[0]:item for item in items()}
    jobs = [(cache,raw,cash.loc[d].to_dict(),dates[d],pieces) for d,pieces in plan.items()]
    arr = np.empty((len(t),80,2,7),dtype="<i8")
    written = np.zeros((len(t),80),bool)
    details = []
    with ProcessPoolExecutor(max_workers=4) as pool:
        for i,(part,info) in enumerate(pool.map(selected,jobs),1):
            details.append(info)
            ch = 0
            for j,a,b,offset in plan[info["day"]]:
                where = slice(offset,offset+b-a)
                check(not written[j,where].any(),"overlap")
                arr[j,where] = part[ch:ch+b-a]
                written[j,where] = True
                ch += b-a
            check(ch==len(part),"unassigned seconds")
            if i%80==0 or i==len(jobs):
                print("days",i,flush=True)
    check(written.all(),"incomplete schedule")
    logs = pd.DataFrame(details)
    earlier = pd.read_csv(OLD/"tape.csv").set_index("date")
    np.testing.assert_array_equal(earlier.loc[logs.day,"seconds_sha"],logs.perp_hash)
    dest.mkdir(parents=True,exist_ok=False)
    with (dest/"paired.npy.gz").open("xb") as out, gzip.GzipFile(
            filename="",fileobj=out,mode="wb",mtime=0,compresslevel=6) as zipped:
        np.save(zipped,arr,allow_pickle=False)
    save(logs,dest/"days.csv")
    save_window(p,t,dest)
    detail = dict(times=len(t),dates=len(logs),cross_midnight=sum((t%DAY)+80*SEC>DAY).item(),
                  array_sha=sha256(arr.tobytes()).hexdigest(),archive_hash=digest(manifest),
                  compared=check_minutes(arr,t,p,s,dest),
                  totals={k:int(logs[k].sum()) for k in ("seconds","spot_rows","seconds_missing",
                                                        "perp_prints","spot_prints")})
    dump(detail,dest/"summary.json")
    print(detail)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
