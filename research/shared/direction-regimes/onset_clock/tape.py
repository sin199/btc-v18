"""Collect the union of all send and cooldown windows, using two independent trade decoders."""
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from pathlib import Path
import os
import sys
import pandas as pd
from .source import check, save, digest, ROOT, PARENT
from premium.calendar import proof, prior_days, url
from premium.tape import collect, program_ok
from near.tape import schedule


def check_files(*names):
    for stem in names:
        for line in (ROOT/(stem+".sha256")).read_text().splitlines():
            h, path = line.split()
            check(digest(ROOT/path)==h, "input pin "+path)


def roster():
    check_files("DESIGN","LOCK")
    selected = pd.read_csv(ROOT/"locked/selected.csv")
    other = pd.read_csv(ROOT/"locked/states.csv.gz")
    blocked = other.loc[other.reason=="cooldown",["clock","window","t","direction"]]
    check(len(selected)==3203 and len(blocked)==359, "locked counts")
    return selected,blocked


def plan():
    selected,blocked = roster()
    return schedule(set(selected.t)|set(blocked.t))


def pin(folder, dest):
    folder.mkdir(exist_ok=True,parents=True)
    clock = plan()
    earlier = prior_days()
    for r in pd.read_csv(PARENT/"premium/days.csv").itertuples():
        check(earlier.setdefault(r.date,r.sha256)==r.sha256, "older day hash")
    def one(day):
        d,u,h = proof(folder,day)
        check(earlier.get(day,h)==h, ("revised ZIP",day))
        return dict(date=d,url=u,sha256=h,previous=int(d in earlier),
                    seconds=sum(hi-lo for _,lo,hi,_ in clock[d]))
    with ThreadPoolExecutor(7) as pool:
        table = pd.DataFrame(list(pool.map(one,clock)))
    save(table,dest)
    print("archives",len(table),"existing",table.previous.sum(),"seconds",table.seconds.sum())


def items():
    table = pd.read_csv(ROOT/"days.csv")
    clock = plan()
    check(table.date.tolist()==list(clock), "day clock")
    for x in table.itertuples():
        check(x.url==url(x.date) and x.seconds==sum(b-a for _,a,b,_ in clock[x.date]),x.date)
        yield x.date,x.url,x.sha256,clock[x.date]


def decode(binary, folder, dest):
    program_ok()
    folder.mkdir(parents=True,exist_ok=True)
    days = list(items())
    info,errors={},[]
    with ProcessPoolExecutor(max_workers=int(os.environ.get("RG19_WORKERS","5"))) as pool:
        jobs={pool.submit(collect,binary,folder,d):d[0] for d in days}
        for i,job in enumerate(as_completed(jobs),1):
            date=jobs[job]
            try:
                info[date]=job.result()
            except Exception as e:
                errors.append((date,str(e)[:120]))
                print("ERROR",errors[-1],flush=True)
                if len(errors)>8:
                    for pending in jobs:
                        pending.cancel()
                    break
            if i==1 or i%20==0 or i==len(days):
                print(i,len(days),sum(v["records"] for v in info.values()),"errors",len(errors),flush=True)
    check(not errors and len(info)==len(days),errors)
    save(pd.DataFrame([info[d[0]] for d in days]),dest)


if __name__=="__main__":
    {"pin":pin,"decode":decode}[sys.argv[1]](*map(Path,sys.argv[2:]))
