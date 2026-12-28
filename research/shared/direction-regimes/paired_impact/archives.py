"""Acquire and pin the 1s BTCUSDT cash archive. Order is deterministic even when requests finish late."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import csv
from pathlib import Path
import subprocess
import sys
import time
import pandas as pd
from spot.source import fetch_one
from .base import HERE,ROOT,PINS,check,cohort,seconds_by_day,save,digest


def run(cache,out,existing=None):
    cache.mkdir(exist_ok=True,parents=True)
    check(digest(ROOT/"spot/archives.csv")==PINS["spot/archives.csv"],"earlier manifest")
    days = seconds_by_day(cohort().t.unique())
    with (ROOT/"spot/archives.csv").open() as f:
        prior = {r["day"]:r for r in csv.DictReader(f)}
    pins = {}
    if existing is not None:
        with existing.open() as f:
            pins = {r["day"]:r for r in csv.DictReader(f)}
        check(list(pins)==list(days),"archive coverage")
    def fetch(day):
        pin = pins.get(day,prior.get(day))
        for k in range(4):
            try:
                row = fetch_one(cache,day,pin)
                check(row["status"]=="ok" or not pin,"revised archive")
                if day in prior:
                    check(row["sha256"]==prior[day]["sha256"],"old archive changed")
                return dict(row,previous=int(day in prior),
                            seconds=sum(b-a for _,a,b,_ in days[day]))
            except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as err:
                if k==3 or "revised" in str(err):
                    raise
                time.sleep(1+k)
    results = {}
    failures = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = {pool.submit(fetch,d):d for d in days}
        for n,fut in enumerate(as_completed(jobs),1):
            day = jobs[fut]
            try:
                results[day] = fut.result()
            except Exception as e:
                failures.append((day,str(e)[:160]))
                print(failures[-1],flush=True)
            if n%40==0 or n==len(jobs):
                print(n,len(jobs),"bytes",sum(int(r["size"]) for r in results.values()),
                      "errors",len(failures),flush=True)
    check(not failures,failures)
    data = pd.DataFrame([results[d] for d in days])
    check(data.seconds.sum()==2667*80,"requested seconds")
    save(data,out)
    print(data.groupby(["previous","status"])[["seconds"]].agg(["count","sum"]))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
