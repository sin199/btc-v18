"""Pin and decode all 37-minute paths required by the additional price-only roster."""
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from pathlib import Path
import os
import sys
import pandas as pd
from near.tape import schedule
from premium.calendar import proof,url
from premium.tape import collect,program_ok
from ..base import check,save,OLD,previous
from ..audit_model import verify
from ..independent import verify_files,read
from .choose import HOME,PRIOR

COLS = ["date","sha256","bytes","schedule","records","selected","jumps","jumps_overlapping",
        "backwards","seconds","seconds_sha","decimal_sha"]


def ids():
    verify_files(HOME,"CHOICES")
    ticks = [int(r["t"]) for r in read(HOME/"locked/roster.csv") if r["kind"]=="only_F"]
    check(len(ticks)==1266 and sorted(set(ticks))==ticks,"additional alerts")
    return ticks


def pin(cache,out):
    previous("days.csv")
    verify("STAGGER_DAYS")
    plan = schedule(ids())
    known = {}
    for file in (OLD/"days.csv",PRIOR/"days.csv"):
        for r in read(file):
            check(known.setdefault(r["date"],r["sha256"])==r["sha256"],"archive revision conflict")
    cache.mkdir(exist_ok=True,parents=True)
    def one(d):
        day,address,h = proof(cache,d)
        check(day==d and address==url(d) and h==known.get(d,h),"official archive "+d)
        return day,address,h,int(day in known),sum(b-a for _,a,b,_ in plan[d])
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one,plan))
    table = pd.DataFrame(rows,columns=["date","url","sha256","known","seconds"])
    save(table,out)
    print(len(table),"dates",table.known.sum(),"previously pinned",table.seconds.sum(),"seconds")


def items():
    verify_files(HOME,"DAYS")
    plan = schedule(ids())
    signed = list(read(HOME/"days.csv"))
    check([r["date"] for r in signed]==list(plan),"coverage")
    for r in signed:
        d = r["date"]
        slots = plan[d]
        check(r["url"]==url(d) and sum(b-a for _,a,b,_ in slots)==int(r["seconds"]),d)
        yield d,r["url"],r["sha256"],slots


def decode(binary,cache,dest):
    program_ok()
    cache.mkdir(parents=True,exist_ok=True)
    jobs = list(items())
    meta = {}
    failures = {}
    with ProcessPoolExecutor(max_workers=int(os.environ.get("RG20_WORKERS","5"))) as pool:
        tasks = {pool.submit(collect,binary,cache,r):r[0] for r in jobs}
        for j,task in enumerate(as_completed(tasks),1):
            day = tasks[task]
            try:
                meta[day] = task.result()
            except Exception as err:
                failures[day] = str(err)[:160]
                print(day,failures[day],flush=True)
                if len(failures)>=5:
                    for pending in tasks:
                        pending.cancel()
                    break
            if j%20==0 or j in (1,len(jobs)):
                print(j,len(jobs),sum(v["records"] for v in meta.values()),"trades",
                      len(failures),"errors",flush=True)
    check(not failures and len(jobs)==len(meta),failures)
    save(pd.DataFrame([meta[r[0]] for r in jobs])[COLS],dest)


if __name__=="__main__":
    {"pin":pin,"decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
