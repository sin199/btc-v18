"""Mirror each ZIP member to independent second and minute decoders in one streaming pass."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from contextlib import ExitStack
from datetime import datetime,timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZipFile
import csv
import json
import os
import subprocess
import sys

import numpy as np
import pandas as pd

from near.archive import fetch
from premium.tape import program_ok
from .base import HERE,check,save,verify

URL="https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def dual(member,detailed,direct,midnight):
    commands=[[str(detailed.resolve()),"perp",str(midnight),"1","0","86400"],
              [str(direct.resolve()),str(midnight)]]
    with ExitStack() as stack:
        out=[stack.enter_context(TemporaryFile()) for _ in commands]
        err=[stack.enter_context(TemporaryFile()) for _ in commands]
        jobs=[stack.enter_context(subprocess.Popen(c,stdin=subprocess.PIPE,stdout=o,stderr=e))
              for c,o,e in zip(commands,out,err,strict=True)]
        try:
            for block in iter(lambda:member.read(1024**2),b""):
                for job in jobs:
                    job.stdin.write(block)
        except BrokenPipeError:
            pass
        finally:
            for job in jobs:
                try:
                    job.stdin.close()
                except BrokenPipeError:
                    pass
        meta=[]
        for job,e,o in zip(jobs,err,out,strict=True):
            result=job.wait()
            e.seek(0)
            message=e.read().decode()
            check(result==0,("decoder",message))
            meta.append([int(v) for v in message.split()])
            o.seek(0)
        a=np.fromfile(out[0],dtype="<i8").reshape(1440,60,14)
        m=np.fromfile(out[1],dtype="<i8").reshape(1440,3)
    records,used,gaps,overlap,backwards=meta[0]
    check(records==used==int(m[:,2].sum()) and gaps==overlap and backwards==0 and
          meta[1]==[records,gaps],"two decoders disagree on order or volume")
    first=(a[:,:,7]>0).argmax(axis=1)
    s=a[np.arange(1440),first,:2]
    check(np.array_equal(s,m[:,:2]) and np.array_equal(a[:,:,7].sum(1),m[:,2]),"open time/price/count")
    live=m[:,2]>0
    delay=m[live,0]-midnight-np.flatnonzero(live)*60000
    check((delay>=0).all() and (delay<60000).all() and not m[~live].any(),"invalid delay")
    return m,gaps


def day(key,cache,first,second,local):
    label=key["date"]
    base=label+".zip"
    name="BTCUSDT-trades-"+base
    check(key["url"]==URL+name,"URL")
    path=cache/(label+".npy")
    info=cache/(label+".json")
    if not (path.exists() and info.exists()):
        found=next((folder/base for folder in local if (folder/base).is_file()),None)
        raw=found.read_bytes() if found is not None else fetch(key["url"])
        check(sha256(raw).hexdigest()==key["sha256"],"archive "+label)
        ts=int(datetime.fromisoformat(label).replace(tzinfo=timezone.utc).timestamp())*1000
        with ZipFile(BytesIO(raw)) as archive:
            member="BTCUSDT-trades-"+label+".csv"
            check(archive.namelist()==[member],"member")
            with archive.open(member) as f:
                m,gaps=dual(f,first,second,ts)
        result=dict(date=label,sha256=key["sha256"],bytes=len(raw),records=int(m[:,2].sum()),gaps=gaps,
                    minutes=int((m[:,2]>0).sum()),verified=sha256(m.tobytes()).hexdigest())
        with path.with_suffix(".writing").open("wb") as f:
            np.save(f,m,allow_pickle=False)
        path.with_suffix(".writing").replace(path)
        info.with_suffix(".summary").write_text(json.dumps(result,sort_keys=True)+"\n")
        info.with_suffix(".summary").replace(info)
    rec=json.loads(info.read_text())
    m=np.load(path,allow_pickle=False)
    check(rec["date"]==label and rec["sha256"]==key["sha256"] and rec["verified"]==sha256(m.tobytes()).hexdigest()
          and m.dtype==np.dtype("<i8") and m.shape==(1440,3) and rec["records"]==m[:,2].sum(),"cache "+label)
    return rec


def run(full,opener,cache,output,*old):
    verify("PAIR_LOCK")
    program_ok()
    check(not output.exists(),"new output")
    cache.mkdir(parents=True,exist_ok=True)
    with (HERE/"rank-lock/days.csv").open() as f:
        manifest=list(csv.DictReader(f))
    targets=sorted(manifest,key=lambda r:(int(r["previous"]),r["date"]))
    complete={}
    failures={}
    workers=max(1,min(5,int(os.environ.get("RG22_WORKERS","3"))))
    with ThreadPoolExecutor(workers) as executor:
        jobs={executor.submit(day,r,cache,full,opener,old):r["date"] for r in targets}
        for i,job in enumerate(as_completed(jobs),1):
            date=jobs[job]
            try:
                complete[date]=job.result()
            except Exception as exc:
                failures[date]=str(exc)[:200]
                print("failed",date,failures[date],flush=True)
                if len(failures)>=4:
                    for task in jobs:
                        task.cancel()
                    break
            if i in (1,7,len(jobs)) or i%25==0:
                print(i,len(jobs),sum(r["records"] for r in complete.values()),"failures",len(failures),flush=True)
    check(not failures and len(complete)==len(manifest),failures)
    save(pd.DataFrame(complete[r["date"]] for r in manifest),output)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
