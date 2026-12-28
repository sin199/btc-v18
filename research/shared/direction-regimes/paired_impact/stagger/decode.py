"""Replay the pinned schedule using JSON-compatible integers.

The first invocation of tape.decode stopped before writing any day. A numpy.int64
in a slot was rejected by the schedule encoder. Preserve that source and its
manifest. Convert each coordinate exactly, with an independent schedule check.
"""
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
from datetime import datetime,timezone
import os
import sys
import numpy as np
import pandas as pd
from premium.tape import program_ok, collect, seconds, key
from ..base import check,save
from .tape import new_times,items as original


def items():
    allowed = {}
    for start in new_times().tolist():
        for stamp in range(start//1000,start//1000+2220,60):
            day = datetime.fromtimestamp(stamp,timezone.utc).date().isoformat()
            allowed.setdefault(day,set()).add(stamp%86400)
    for day,url,h,raw in original():
        slots = [tuple(map(int,slot)) for slot in raw]
        idx = seconds(slots)
        expected = np.asarray(sorted(allowed.pop(day)))[:,None]+np.arange(60)
        check(raw==slots and np.array_equal(idx,expected.ravel()) and len(key(slots))==64,day)
        yield day,url,h,slots
    check(not allowed,"uncovered days")


def run(binary,folder,target):
    program_ok()
    folder.mkdir(exist_ok=True,parents=True)
    jobs = list(items())
    info,fail = {},{}
    with ProcessPoolExecutor(max_workers=int(os.environ.get("RG20_WORKERS","5"))) as pool:
        refs = {pool.submit(collect,binary,folder,r):r[0] for r in jobs}
        for i,job in enumerate(as_completed(refs),1):
            day = refs[job]
            try:
                info[day] = job.result()
            except Exception as e:
                fail[day] = str(e)[:180]
                print(day,fail[day],flush=True)
                if len(fail)>5:
                    for x in refs:
                        x.cancel()
                    break
            if i==1 or i%20==0 or i==len(jobs):
                print(i,len(jobs),sum(r["records"] for r in info.values()),"trades",
                      len(fail),"errors",flush=True)
    check(not fail and len(info)==len(jobs),fail)
    table = pd.DataFrame([info[k[0]] for k in jobs])
    save(table[["date","sha256","bytes","schedule","records","selected","jumps","jumps_overlapping",
                "backwards","seconds","seconds_sha","decimal_sha"]],target)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
