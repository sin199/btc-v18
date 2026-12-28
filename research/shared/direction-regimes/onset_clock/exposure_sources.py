"""Whole-day cross-check. Choose control dates from the same manifest without using outcomes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import sys
import pandas as pd
from spot.mismatch.fetch import get
from .source import ROOT, PARENT, check,save
from .tape import check_files


def pairs():
    check_files("DESIGN","LOCK","MARKET")
    frame = pd.read_csv(ROOT/"market/totals.csv")
    delta = dict(zip(pd.to_datetime(frame.utc,unit="ms",utc=True).dt.date,frame.difference,strict=True))
    check(len(delta)==903,"dates")
    clean = {t for t,k in delta.items() if k==0}
    for bad in sorted(set(delta)-clean):
        options = [a for a in clean if (bad.year,bad.month)==(a.year,a.month)]
        control = min(options,key=lambda a:(abs(a-bad),a))
        clean.remove(control)
        yield str(bad),str(control)


def select(cache):
    days = pd.read_csv(ROOT/"days.csv").set_index("date").sha256.to_dict()
    previous = {}
    for path in ["spot/mismatch/sources.csv","tape/sources.csv","spot/prints/archives.csv"]:
        z = pd.read_csv(PARENT/path)
        for row in z.itertuples():
            check(previous.setdefault(row.url,row.sha256)==row.sha256,"inconsistent older pins")
    from spot.mismatch.fetch import url
    for bad,control in pairs():
        for day,kind in [(bad,"outlier"),(control,"matched")]:
            for source in ["trades","aggTrades","1m"]:
                pin = previous.get(url(day,source))
                if source=="trades":
                    check(not pin or pin==days[day], "new vs old manifest")
                    pin = days[day]
                yield cache,day,bad,kind,source,pin


def run(cache,dest):
    cache.mkdir(exist_ok=True,parents=True)
    jobs = list(select(cache))
    check(len(jobs)==114,"pairs")
    result = []
    with ThreadPoolExecutor(5) as pool:
        for i,value in enumerate(pool.map(get,jobs),1):
            result.append(value)
            if i%12==0 or i==len(jobs):
                print(i,"/",len(jobs),sum(r[5] for r in result),"bytes",flush=True)
    data = pd.DataFrame(result,columns=["day","pair","group","kind","sha256","bytes","url"])
    check(data.url.is_unique,"archive repeats")
    save(data,dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
