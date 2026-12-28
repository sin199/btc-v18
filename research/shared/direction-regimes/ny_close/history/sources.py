"""Verify each public monthly input and all older daily trade digests before evaluation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import csv
import re
import subprocess
import sys

import pandas as pd

import market
from ..design import ROOT, check, save, verify, digest

HERE = ROOT/"history"
MONTHS = pd.period_range("2020-01","2021-11",freq="M").astype(str).tolist()
BASE = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"


def days():
    d = date(2020,1,1)
    while d<date(2021,12,1):
        if d.weekday()<5:
            yield d.isoformat()
        d += timedelta(days=1)


def archives():
    for month in MONTHS:
        for kind in ("perp","spot","fee"):
            yield kind,month,market.address(kind,month)
    for d in days():
        yield "trades",d,BASE+"BTCUSDT-trades-"+d+".zip"


def get(url):
    check(url.startswith(market.BASE) and ".." not in url,"Binance domain")
    p = subprocess.run(["curl","-q","-sS","--retry","4","--proto","=https","--max-time",
                        "150","-w","%{http_code}",url],check=True,stdout=subprocess.PIPE)
    code = int(p.stdout[-3:])
    check(code in (200,404),(url,code))
    return code,p.stdout[:-3]


def proof(cache,kind,dt,url):
    file = cache/(kind+"-"+dt+".CHECKSUM")
    if not file.exists():
        status,raw = get(url+".CHECKSUM")
        if status==404:
            check(kind=="trades" and get(url)[0]==404,"incomplete checksums")
            return "missing"
        file.write_bytes(raw)
    h,name = file.read_text().split()
    check(re.fullmatch("[0-9a-f]{64}",h) and name.lstrip("*")==url.split("/")[-1],"checksum label")
    return h


def gather(cache,dest):
    verify("HISTORY_DESIGN")
    cache.mkdir(parents=True,exist_ok=True)
    with (ROOT.parent/"sources.csv").open() as f:
        pins = {(r["tag"],r["month"]):r for r in csv.DictReader(f)}
    def task(item):
        kind,dt,url = item
        h = proof(cache,*item)
        if kind!="trades":
            if (kind,dt) in pins:
                ref = pins[kind,dt]
                check((ref["url"],ref["sha256"])==(url,h),"earlier digest")
            p = cache/(kind+"-"+dt+".zip")
            if not p.exists():
                status,data = get(url)
                check(status==200 and sha256(data).hexdigest()==h,url)
                p.write_bytes(data)
            check(digest(p)==h,"month cache")
        return dict(kind=kind,period=dt,url=url,sha256=h)
    with ThreadPoolExecutor(6) as pool:
        table = pd.DataFrame(pool.map(task,archives()))
    check(len(table)==3*23+len(list(days())),"complete calendar")
    save(table,dest)
    print(table.groupby("kind").size().to_dict(),"missing",int(sum(table.sha256=="missing")))


def files(cache=None):
    verify("HISTORY_DESIGN","HISTORY_SOURCES")
    with (HERE/"sources.csv").open() as f:
        entries = list(csv.DictReader(f))
    for row,request in zip(entries,archives(),strict=True):
        kind,d,url = request
        check((row["kind"],row["period"],row["url"])==request,"wrong source order")
        if cache is not None:
            proof_file = cache/(kind+"-"+d+".CHECKSUM")
            if row["sha256"]!="missing":
                check(proof_file.read_text().split()[0]==row["sha256"],"wrong cache digest")
            if kind!="trades":
                check(digest(cache/(kind+"-"+d+".zip"))==row["sha256"],"wrong ZIP")
    return entries


if __name__=="__main__":
    gather(*map(Path,sys.argv[1:]))
