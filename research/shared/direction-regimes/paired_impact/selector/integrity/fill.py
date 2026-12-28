"""Complete the daily print-count calendar. Raw files decoded only once per missing date."""
from concurrent.futures import ThreadPoolExecutor,ProcessPoolExecutor
from pathlib import Path
from datetime import date,timedelta
import os
import sys
import pandas as pd
from premium.calendar import proof,url
from premium.tape import program_ok,collect
from ...base import OLD,check,previous,save
from ...audit_model import verify
from ...independent import read,verify_files
from ..choose import HOME as SELECT,PRIOR
from ..archives import COLS

LOCAL = Path(__file__).resolve().parent
ALL = [(date(2023,12,1)+timedelta(days=i)).isoformat() for i in range(1096)]


def known():
    previous("days.csv","tape.csv")
    verify("STAGGER_DAYS","STAGGER_MARKET")
    verify_files(SELECT,"DAYS")
    seen = {}
    for root in (OLD,PRIOR,SELECT):
        for r in read(root/"days.csv"):
            day = r["date"]
            check(r["url"]==url(day) and seen.setdefault(day,r["sha256"])==r["sha256"],day)
    check(len(seen)==1026 and set(seen)<=set(ALL) and ALL[-1]=="2026-11-30","dates")
    return seen


def pin(folder,target):
    earlier = known()
    todo = [d for d in ALL if d not in earlier]
    folder.mkdir(exist_ok=True,parents=True)
    with ThreadPoolExecutor(4) as pool:
        rec = list(pool.map(lambda d:proof(folder,d),todo))
    check([r[0] for r in rec]==todo and len(todo)==70,"dates missing")
    save(pd.DataFrame(rec,columns=["date","url","sha256"]),target)
    print(len(rec),"additional official digests")


def fill(binary,cache,target):
    program_ok()
    earlier = known()
    verify_files(LOCAL,"FILL")
    cache.mkdir(exist_ok=True,parents=True)
    jobs = [(r["date"],r["url"],r["sha256"],[(0,0,60,0),(0,86340,86400,0)]) for r in read(LOCAL/"missing.csv")]
    check([j[0] for j in jobs]==[d for d in ALL if d not in earlier] and all(j[1]==url(j[0]) for j in jobs),"pin")
    result = []
    with ProcessPoolExecutor(int(os.environ.get("RG20_FILL_WORKERS","2"))) as pool:
        for j,meta in enumerate(pool.map(collect,[binary]*len(jobs),[cache]*len(jobs),jobs),1):
            check(meta["seconds"]==120 and meta["records"]>0 and meta["backwards"]==0,"daily record")
            result.append(meta)
            if j%10==0 or j==1:
                print(j,len(jobs),sum(r["records"] for r in result),"prints",flush=True)
    save(pd.DataFrame(result)[COLS],target)


if __name__=="__main__":
    {"pin":pin,"fill":fill}[sys.argv[1]](*map(Path,sys.argv[2:]))
