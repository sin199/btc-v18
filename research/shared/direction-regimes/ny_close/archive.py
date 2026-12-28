"""Check the public archive manifest, then decode only the two locked windows per date."""
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from pathlib import Path
import os
import sys

import pandas as pd
from near.tape import schedule
from premium.calendar import proof, url
from premium.tape import collect, program_ok
from paired_impact.early.archive import pins
from paired_impact.selector.archives import COLS
from .design import ROOT, BEFORE, check, verify, save

CAL = BEFORE/"selector/integrity/calendar/daily.csv"


def jobs():
    verify("CODE","LOCK")
    calls = pd.read_csv(ROOT/"locked/calls.csv")
    digests = pins()
    plan = schedule(calls.t.tolist())
    check(len(plan)==782 and list(plan)==calls.day.unique().tolist(),"complete paired calendar")
    rows = []
    for day,slots in plan.items():
        check(len(slots)==2 and slots[1][1]-slots[0][1]==3600 and
              all(b-a==2220 for _,a,b,_ in slots),day)
        rows.append((day,url(day),digests[day],slots))
    return rows


def register(proofs,dest):
    proofs.mkdir(exist_ok=True,parents=True)
    work = jobs()
    def one(job):
        day,link,h,s = job
        check(proof(proofs,day)==(day,link,h),day)
        return dict(date=day,url=link,sha256=h,first_utc_second=s[0][1],
                    second_utc_second=s[1][1],seconds=4440)
    with ThreadPoolExecutor(5) as pool:
        days = pd.DataFrame(pool.map(one,work))
    save(days,dest)
    print("Pinned",len(days),"ZIP digests",days.seconds.sum(),"requested seconds")


def items():
    verify("DAYS")
    todo = jobs()
    for r,(day,link,h,s) in zip(pd.read_csv(ROOT/"days.csv").itertuples(),todo,strict=True):
        check((r.date,r.url,r.sha256,r.first_utc_second,r.second_utc_second,r.seconds)
              == (day,link,h,s[0][1],s[1][1],4440),day)
    return todo


def decode(program,cache,dest):
    verify("FORECAST_CHECK")
    program_ok()
    cache.mkdir(exist_ok=True,parents=True)
    todo = items()
    metadata = {}
    errors = []
    workers = min(6,max(1,int(os.getenv("NY_WORKERS","5"))))
    with ProcessPoolExecutor(workers) as pool:
        pending = {pool.submit(collect,program,cache,j):j[0] for j in todo}
        for n,f in enumerate(as_completed(pending),1):
            day = pending[f]
            try:
                metadata[day] = f.result()
            except Exception as e:
                errors.append((day,str(e)[:160]))
                print("Failure",errors[-1],flush=True)
                if len(errors)>=5:
                    for task in pending:
                        task.cancel()
                    break
            if n%40==0 or n in [1,len(todo)]:
                print(n,len(todo),sum(x["records"] for x in metadata.values()),"records",
                      len(errors),"failures",flush=True)
    check(not errors and len(metadata)==len(todo),str(errors))
    tape = pd.DataFrame([metadata[j[0]] for j in todo])[COLS]
    keys = ["sha256","bytes","records","jumps"]
    prior = pd.read_csv(CAL).set_index("date")
    pd.testing.assert_frame_equal(prior.loc[tape.date,keys],tape.set_index("date")[keys],
                                  check_exact=True)
    save(tape,dest)


if __name__=="__main__":
    {"register":register,"decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
