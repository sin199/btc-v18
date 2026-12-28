"""Incremental futures paths for the precommitted K experiment."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import os
from pathlib import Path
import sys
import pandas as pd

from near.tape import schedule
from premium.calendar import url
from premium.tape import collect, program_ok
from onset_clock.tape import roster
from ..base import check, save
from ..independent import verify_files, read
from ..selector.archives import COLS, ids
from ..selector.integrity.fill import known, LOCAL
from .learn import ROOT


def route():
    verify_files(ROOT,"LOCK")
    selected,blocked = roster()
    previous = set(selected.t) | set(blocked.t)
    supplemental = set(ids())
    rows = []
    for r in read(ROOT/"locked/roster.csv.gz"):
        t = int(r["t"])
        origin = "old" if t in previous else "selector" if t in supplemental else "additional"
        check(r["take_O"]!="True" or origin=="old","O reference coverage")
        rows.append(dict(t=t,source=origin,duplicate=int(t in previous and t in supplemental)))
    book = pd.DataFrame(rows)
    check(book.t.is_unique and book.t.is_monotonic_increasing and len(book)==2256,"time keys")
    return book


def pins():
    data = known()
    verify_files(LOCAL,"FILL")
    for r in read(LOCAL/"missing.csv"):
        d = r["date"]
        check(d not in data and r["url"]==url(d),"duplicate day")
        data[d] = r["sha256"]
    check(len(data)==1096,"original archive day table")
    return data


def plan(book):
    hashes = pins()
    requested = schedule(book.loc[book.source=="additional","t"].tolist())
    return [(day,url(day),hashes[day],parts) for day,parts in requested.items()]


def register(proofs,dest):
    trace = route()
    rows = []
    for day,address,sha,parts in plan(trace):
        key,file = (proofs/(day+".CHECKSUM")).read_text().split()
        check(key==sha and file.lstrip("*")==address.split("/")[-1], day)
        rows.append(dict(date=day,sha256=sha,url=address,seconds=sum(end-start for _,start,end,_ in parts)))
    days = pd.DataFrame(rows)
    dest.mkdir(exist_ok=False,parents=True)
    save(trace,dest/"routes.csv")
    save(days,dest/"days.csv")
    print(trace.groupby("source").size().to_string())
    print(len(days),"additional day reads",days.seconds.sum(),"requested seconds")


def items():
    verify_files(ROOT,"ROUTES")
    trace = route()
    pd.testing.assert_frame_equal(trace,pd.read_csv(ROOT/"routes/routes.csv"),check_exact=True)
    for row,item in zip(read(ROOT/"routes/days.csv"),plan(trace),strict=True):
        d,link,h,slots = item
        check(row["date"]==d and row["url"]==link and row["sha256"]==h
              and int(row["seconds"])==sum(b-a for _,a,b,_ in slots),d)
        yield item


def decode(program,cache,out):
    program_ok()
    cache.mkdir(parents=True,exist_ok=True)
    jobs = list(items())
    meta,errors = {},{}
    with ProcessPoolExecutor(int(os.getenv("EARLY_WORKERS",5))) as workers:
        pending = {workers.submit(collect,program,cache,x):x[0] for x in jobs}
        for j,task in enumerate(as_completed(pending),1):
            d = pending[task]
            try:
                meta[d] = task.result()
            except Exception as exc:
                errors[d] = str(exc)[:160]
                print(d,errors[d],flush=True)
                if len(errors)>=5:
                    for x in pending:
                        x.cancel()
                    break
            if j%25==0 or j in [1,len(jobs)]:
                print(j,len(jobs),sum(r["records"] for r in meta.values()),"raw trades",len(errors),"errors",flush=True)
    check(not errors and len(meta)==len(jobs),errors)
    save(pd.DataFrame([meta[r[0]] for r in jobs])[COLS],out)


if __name__=="__main__":
    {"register":register,"decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
