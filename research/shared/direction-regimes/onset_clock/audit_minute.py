"""Second reader. Use stdlib CSV, UTC arithmetic and exact Decimal units, not market.unpack."""
from csv import DictReader, reader
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np

HERE = Path(__file__).resolve().parent
MS = 60_000
TERM = 480*MS


def first(iso):
    return (date.fromisoformat(iso)-date(1970,1,1)).days*86_400_000


def need(x, info):
    if not x:
        raise RuntimeError(info)


def rows(path, sha, name):
    h, member = Path(str(path)+".CHECKSUM").read_text().split()
    need(sha == h == sha256(path.read_bytes()).hexdigest() and member.lstrip("*") == name, name)
    with ZipFile(path) as z:
        need(z.namelist()==[name[:-3]+"csv"], name)
        with z.open(z.namelist()[0]) as f:
            for k, r in enumerate(reader(TextIOWrapper(f,encoding="ascii"))):
                if k or r[0].isdecimal():
                    yield r


def units(text, scale):
    v = D(text)*scale
    i = int(v)
    if v != i:
        raise RuntimeError(text)
    return i


def run(cache, arrays, dest):
    control = json.loads((HERE/"months.json").read_text())
    with (HERE.parent/"sources.csv").open() as f:
        plan = {(r["tag"],r["month"]): r for r in DictReader(f)
                if r["tag"] in {"perp","spot","mark","fee"} and "2021-12" <= r["month"] <= "2026-11"}
    need(len(plan)==240,"month count")
    start = first("2021-12-01")
    stop = first("2026-12-01")
    count = (stop-start)//MS
    payments = {}
    marks = {}
    summary = {}
    for tag in ["perp","spot","mark","fee"]:
        book = np.zeros((count,7),dtype=np.int64) if tag in {"perp","spot"} else None
        n = partial = zero = micro_rows = 0
        prev = -1
        for code, m in sorted(plan):
            if code!=tag:
                continue
            rec = plan[tag,m]
            lo = first(m+"-01")
            y, mn = map(int,m.split("-"))
            hi = first(date(y+(mn==12),mn%12+1,1).isoformat())
            path = cache/(tag+"-"+m+".zip")
            before = n
            for r in rows(path,rec["sha256"],rec["url"].rsplit("/",1)[1]):
                n += 1
                raw = int(r[0])
                factor = 1000 if raw>=10**15 else 1
                micro_rows += factor==1000
                t = raw//factor
                need(t>prev and lo<=t<hi and t*factor==raw, (tag,t))
                prev = t
                if tag=="fee":
                    # Round to nearest UTC settlement, retaining the reported subsecond timestamp.
                    boundary = round(t/TERM)*TERM
                    need(abs(t-boundary)<=1000 and r[1]=="8" and boundary not in payments,t)
                    payments[boundary] = (t,D(r[2]))
                    continue
                end = int(r[6])+1
                need(t%MS==0 and raw<end<=(t+MS)*factor, t)
                if end != (t+MS)*factor:
                    need(tag=="spot", t)
                    partial += 1
                    continue
                if tag=="mark":
                    if (t+MS)%TERM==0:
                        marks[t+MS] = D(r[4])
                    continue
                scale = 1000 if tag=="perp" else 10**8
                o,h,l,c = (units(k,100) for k in r[1:5])
                q,b,k = units(r[5],scale),units(r[9],scale),int(r[8])
                need(0<l<=min(o,c)<=max(o,c)<=h and q>=b>=0 and k>=0 and (q==0)==(k==0),t)
                zero += q==0
                book[(t-start)//MS] = o,h,l,c,q,b,k
            need(n-before==int(rec["rows"]), (tag,m))
        summary[tag] = dict(records=n,partial=partial,microsecond_rows=micro_rows)
        if book is not None:
            file = arrays/(tag+".npy")
            need(sha256(file.read_bytes()).hexdigest()==control["hashes"][file.name],tag)
            other = np.load(file,allow_pickle=False,mmap_mode="r")
            np.testing.assert_array_equal(book,other,strict=True)
            summary[tag].update(compared_slots=count,absent=count-n,zero=zero)
            del book
        print(tag,summary[tag],flush=True)
    day = first("2026-06-29")
    recovered = 0
    daily = rows(cache/"mark-2026-06-29.zip",control["day_sha"],control["official_day"].split("/")[-1])
    for i, r in enumerate(daily):
        end = day+(i+1)*MS
        need(int(r[0])==end-MS and int(r[6])==end-1 and D(r[4])>0,"day grid")
        if end%TERM==0:
            need(end not in marks,"not a gap")
            marks[end] = D(r[4])
            recovered += 1
    need(i==1439 and recovered==3,"day length")
    with (HERE/"settlements.csv").open() as f:
        exact = [(int(x["boundary"]),int(x["event_ms"]),D(x["rate"]),D(x["mark"]))
                 for x in DictReader(f)]
    wanted = [(b,*payments[b],marks[b]) for b in range(first("2023-12-01"),stop,TERM)]
    need(exact==wanted and len(exact)==3288,"event time / rate / mark")
    summary.update(archives=len(plan)+1,recovered=recovered,
                   settlements=len(wanted),settlements_off_boundary=sum(b!=t for b,t,_,_ in wanted),
                   max_abs_offset_ms=max(abs(b-t) for b,t,_,_ in wanted))
    with dest.open("x") as f:
        json.dump(summary,f,sort_keys=True,indent=2)
        f.write("\n")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
