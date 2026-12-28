"""Daily source inventory and double decode for the previously unpriced L and R clocks."""
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from pathlib import Path
import os
import sys
import pandas as pd
from near.tape import schedule
from premium.calendar import proof,url
from premium.tape import collect, program_ok
from ..base import OLD,check,previous,save
from ..audit_model import verify

HERE = Path(__file__).resolve().parent


def new_times():
    verify("STAGGER")
    v = pd.read_csv(HERE/"locked/selected.csv")
    t = v.loc[v.clock.ne("K"),"t"]
    check(t.nunique()==len(t)==1097 and t.is_monotonic_increasing,"new clock pins")
    return t.to_numpy()


def pin(folder,out):
    previous("days.csv")
    existing = pd.read_csv(OLD/"days.csv").set_index("date").sha256.to_dict()
    plan = schedule(new_times())
    folder.mkdir(parents=True,exist_ok=True)
    def get(day):
        date,u,h = proof(folder,day)
        check(day==date and u==url(day) and h==existing.get(day,h),"changed archive "+day)
        size = sum(b-a for _,a,b,_ in plan[day])
        return day,u,h,int(day in existing),size
    with ThreadPoolExecutor(6) as pool:
        records = list(pool.map(get,plan))
    tab = pd.DataFrame(records,columns=["date","url","sha256","previous","seconds"])
    save(tab,out)
    print(len(tab),"days",tab.previous.sum(),"prior",tab.seconds.sum(),"seconds")


def items():
    verify("STAGGER_DAYS")
    plan = schedule(new_times())
    data = pd.read_csv(HERE/"days.csv")
    check(data.date.tolist()==list(plan),"day order")
    for row in data.itertuples():
        slots = plan[row.date]
        check(url(row.date)==row.url and row.seconds==sum(b-a for _,a,b,_ in slots),"archive")
        yield row.date,row.url,row.sha256,slots


def decode(program,cache,out):
    program_ok()
    cache.mkdir(exist_ok=True,parents=True)
    dates = list(items())
    records,failures = {},{}
    n = int(os.environ.get("RG20_WORKERS","5"))
    with ProcessPoolExecutor(max_workers=n) as pool:
        jobs = {pool.submit(collect,program,cache,item):item[0] for item in dates}
        for j,task in enumerate(as_completed(jobs),1):
            day = jobs[task]
            try:
                records[day] = task.result()
            except Exception as ex:
                failures[day] = str(ex)[:200]
                print(day,failures[day],flush=True)
                if len(failures)>=5:
                    for pending in jobs:
                        pending.cancel()
                    break
            if j%20==0 or j==1 or j==len(dates):
                print(j,len(dates),sum(x["records"] for x in records.values()),"trades",
                      len(failures),"failures",flush=True)
    check(not failures,failures)
    table = pd.DataFrame([records[x[0]] for x in dates])
    save(table[["date","sha256","bytes","schedule","records","selected","jumps","jumps_overlapping",
                "backwards","seconds","seconds_sha","decimal_sha"]],out)


if __name__=="__main__":
    {"pin":pin,"decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
