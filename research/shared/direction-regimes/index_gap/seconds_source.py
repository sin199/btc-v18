"""Reacquire all market days intersecting RG22. Only keep the verified scheduled seconds."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import csv
import os
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd
from market import utc
from near.tape import schedule
from near.archive import fetch
from onset_clock.tape import items
from premium.tape import program_ok,verify as day_check,seconds
from spot.prints.collect import run_decoder

from .base import HERE,OLD,check,verify,previous,save

WIDTH=2220


def tasks():
    verify("LOCK","TIMING_LOCK","RECEIPT_DESIGN")
    previous("days.csv","tape.csv")
    program_ok()
    moments=pd.read_csv(HERE/"locked/calls.csv").t.to_numpy()
    check(len(moments)==1701 and np.min(np.diff(moments))>=3_600_000,"isolated slots")
    days=schedule(moments.tolist())
    meta=pd.read_csv(OLD/"tape.csv").set_index("date",drop=False).to_dict("index")
    todo=[(item,meta[item[0]]) for item in items() if item[0] in days]
    check([j[0][0] for j in todo]==list(days) and len(todo)==812,"archive coverage")
    return moments,todo


def load(folder,item,info):
    batch=np.load(folder/(item[0]+".npy"),allow_pickle=False,mmap_mode="r")
    day_check(info,batch,item)
    return batch


def decode(program,cache,archives,item,info):
    day,url,zid,slots=item
    dest=cache/(day+".npy")
    if not dest.exists():
        disk=archives/(day+".zip")
        blob=disk.read_bytes() if disk.exists() else fetch(url)
        check(sha256(blob).hexdigest()==zid==info["sha256"] and len(blob)==info["bytes"],"archive "+day)
        member="BTCUSDT-trades-"+day+".csv"
        with ZipFile(BytesIO(blob)) as z:
            check(z.namelist()==[member],"member "+day)
            with z.open(member) as f:
                data,counts=run_decoder(f,program,"perp",day,slots)
        expected=[info[key] for key in ("records","selected","jumps","jumps_overlapping","backwards")]
        check(counts==expected,"counts "+day)
        # The previous two decoders published their hashes, not the second arrays.
        day_check(info,data,item)
        part=dest.with_suffix(".partial")
        with part.open("wb") as out:
            np.save(out,data,allow_pickle=False)
        part.replace(dest)
    data=load(cache,item,info)
    return dict(date=day,url=url,sha256=zid,bytes=info["bytes"],records=info["records"],seconds=len(data),
                selected=info["selected"],id_gaps=info["jumps"],seconds_sha=sha256(data.tobytes()).hexdigest())


def run(program,cache,archives,dest):
    check(not dest.exists(),"new output")
    cache.mkdir(exist_ok=True,parents=True)
    stamps,todo=tasks()
    workers=min(6,max(1,int(os.environ.get("RG22_WORKERS","4"))))
    errors=[]
    completed={}
    with ThreadPoolExecutor(workers) as pool:
        pending={pool.submit(decode,program,cache,archives,*x):x[0][0] for x in todo}
        for i,f in enumerate(as_completed(pending),1):
            day=pending[f]
            try:
                completed[day]=f.result()
            except Exception as exc:
                errors.append((day,str(exc)[:200]))
                print("Failed",errors[-1],flush=True)
                if len(errors)>=5:
                    for job in pending:
                        job.cancel()
                    break
            if i%25==0 or i==1 or i==len(todo):
                print(i,"/",len(todo),"records",sum(v["records"] for v in completed.values()),
                      "failed",len(errors),flush=True)
    check(not errors and len(completed)==len(todo),errors)
    save(pd.DataFrame(completed[day] for day in sorted(completed)),dest)


def windows(folder):
    verify("RECEIPT_DAYS")
    times,todo=tasks()
    starts=times//1000
    x=np.empty((len(starts),WIDTH,14),dtype="<i8")
    received=np.zeros((len(starts),WIDTH),bool)
    with (HERE/"seconds-days.csv").open() as table:
        for (item,info),record in zip(todo,csv.DictReader(table),strict=True):
            day=item[0]
            z=load(folder,item,info)
            check(day==record["date"] and record["sha256"]==info["sha256"] and
                  record["seconds_sha"]==info["seconds_sha"],"day alignment")
            stamp=seconds(item[3])+utc(day)//1000
            for i in np.flatnonzero((starts+WIDTH>stamp[0])&(starts<=stamp[-1])):
                a,b=np.searchsorted(stamp,[starts[i],starts[i]+WIDTH])
                dst=stamp[a:b]-starts[i]
                check(not received[i,dst].any(),"repeated second")
                received[i,dst]=True
                x[i,dst,:]=z[a:b,:]
    check(received.all(),"incomplete window")
    return times,x


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
