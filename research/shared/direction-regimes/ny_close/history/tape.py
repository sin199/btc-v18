"""Daily raw trade check for the 500 pre-training weekdays, in the two fixed windows."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import os
import sys
import pandas as pd

from near.tape import schedule
from premium.tape import program_ok, collect, read, seconds
from paired_impact.selector.archives import COLS
from .sources import HERE, files
from ..design import verify, check, save


def jobs():
    verify("HISTORY_LOCK","HISTORY_INPUT_CHECK")
    times = pd.read_csv(HERE/"locked/calls.csv").t.tolist()
    plan = schedule(times)
    dates = [x for x in files() if x["kind"]=="trades"]
    check(len(plan)==len(dates)==500,"archives")
    for row,(d,slots) in zip(dates,plan.items(),strict=True):
        check(d==row["period"] and row["sha256"]!="missing","incomplete archive coverage")
        check(len(slots)==2 and slots[1][1]-slots[0][1]==3600 and
              all(h-l==2220 for _,l,h,_ in slots),"fixed span")
        yield (d,row["url"],row["sha256"],slots)


def run(program,cache,dest):
    verify("HISTORY_TAPE_CODE")
    program_ok()
    cache.mkdir(parents=True,exist_ok=True)
    tasks = list(jobs())
    found = {}
    problems = {}
    total = 0
    with ProcessPoolExecutor(max_workers=min(5,max(1,int(os.environ.get("NY_WORKERS","5"))))) as pool:
        queue = {pool.submit(collect,program,cache,job):job[0] for job in tasks}
        for j,item in enumerate(as_completed(queue),1):
            d = queue[item]
            try:
                found[d] = item.result()
                total += found[d]["records"]
            except Exception as e:
                problems[d] = str(e)[:180]
                print("Issue",d,problems[d],flush=True)
                if len(problems)>=5:
                    for z in queue:
                        z.cancel()
                    break
            if j in (1,5,10) or j%50==0:
                print(j,total,"records",len(problems),"issues",flush=True)
    check(not problems and len(found)==500,problems)
    df = pd.DataFrame([found[d] for d,_,_,_ in tasks])[COLS]
    save(df,dest)
    print(df[["bytes","records","selected","seconds","jumps","backwards"]].sum().to_dict())


def recover(cache,tape):
    verify("HISTORY_TAPE_CODE","HISTORY_TAPE")
    pinned = pd.read_csv(tape)
    check(len(pinned)==500,"weekday count")
    from market import utc
    for job,row in zip(jobs(),pinned.to_dict("records"),strict=True):
        data,stats = read(cache,job)
        check(stats==row,"metadata")
        grid = seconds(job[3])+utc(job[0])//1000
        for j in [0,2220]:
            check(grid[j+2219]==grid[j]+2219,"seconds")
            yield int(grid[j])*1000,data[j:j+2220]


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
