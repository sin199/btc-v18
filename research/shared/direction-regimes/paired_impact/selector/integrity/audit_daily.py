"""Check counts from monthly ZIP members and independently resolve date tags and matched days."""
from collections import defaultdict,Counter
from csv import reader
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile
import sys
from datetime import date,datetime,timedelta,timezone
from ...independent import HOME,OLD,read,demand,output,verify_files

P = HOME/"selector"
LOCAL = P/"integrity"


def union(first,rest):
    data = defaultdict(list)
    for name,folder,table,index in [("old",OLD,OLD/"tape.csv","days.csv"),
                                    ("timing",HOME/"stagger",HOME/"stagger/tape.csv","days.csv"),
                                    ("price",P,first,"days.csv"),
                                    ("other",LOCAL,rest,"missing.csv")]:
        pins = {r["date"]:r["sha256"] for r in read(folder/index)}
        for r in read(table):
            day = r["date"]
            demand(r["sha256"]==pins.pop(day) and r["seconds_sha"]==r["decimal_sha"],day)
            data[day].append((name,*(r[k] for k in ["sha256","records","bytes","jumps"])))
        demand(not pins,"absent day")
    return data


def raw(cache,proofs,first,rest,agenda,dest):
    verify_files(LOCAL,"FILL")
    data = union(first,rest)
    pins = {r["month"]:r["sha256"] for r in read(HOME.parent/"sources.csv") if r["tag"]=="perp"}
    count = defaultdict(Counter)
    n_minute = 0
    for m in sorted(k for k in pins if "2023-12"<=k<="2026-11"):
        f = cache/("perp-"+m+".zip")
        demand(sha256(f.read_bytes()).hexdigest()==pins[m],m)
        with ZipFile(f) as z:
            name, = z.namelist()
            with z.open(name) as file:
                for rec in reader(TextIOWrapper(file,encoding="utf8")):
                    if rec[0]=="open_time":
                        continue
                    t = int(rec[0])
                    demand(t==1701388800000+n_minute*60000 and int(rec[6])==t+59999,"discontinuous minute")
                    day = t//86400000-1701388800000//86400000
                    empty = int(rec[8])==0
                    demand(empty==(Decimal(rec[5])==0),t)
                    count[day].update(lines=1,trades=int(rec[8]),empty=int(empty))
                    n_minute += 1
    tests = 0
    for j,row in enumerate(read(agenda/"daily.csv")):
        d = (date(2023,12,1)+timedelta(days=j)).isoformat()
        demand(row["date"]==d,d)
        x = data.pop(d)
        demand(len(x)==int(row["copies"]) and row["source"]==x[0][0],"source order")
        want = tuple(row[k] for k in ["sha256","records","bytes","jumps"])
        stamp,filename = (proofs/(d+".CHECKSUM")).read_text().split()
        demand(filename.lstrip("*")=="BTCUSDT-trades-"+d+".zip" and stamp==want[0] and
               all(y[1:]==want for y in x),d)
        cell = count.pop(j)
        demand(cell["lines"]==1440 and cell["trades"]==int(row["minutes"]) and
               cell["empty"]==int(row["empty"]) and int(row["difference"])==
               int(row["records"])-cell["trades"],d)
        tests += 1
    demand(not count and not data and tests==1096 and n_minute==1096*1440,"year coverage")
    output(dict(days=tests,minutes=n_minute,months=36,ledger_sources=4,differences=0),dest)


def audit(first,rest,agenda,extra,report,dest):
    data = union(first,rest)
    dates = {r["date"]:r for r in read(agenda/"daily.csv")}
    demand(len(dates)==1096 and dates.keys()==data.keys(),"calendar")
    for d,items in data.items():
        x = dates[d]
        demand(all(u[1:]==tuple(x[k] for k in ("sha256","records","bytes","jumps")) for u in items),d)
    events = {d for d,r in dates.items() if int(r["minutes"])!=int(r["records"]) or int(r["empty"])}
    old = {r["day"]:(r["pair"],r["group"]) for r in read(OLD/"exposure-files.csv")}
    picks = dict(old)
    for d in sorted(events-old.keys()):
        today = date.fromisoformat(d)
        for gap in range(1,32):
            both = [str(today+timedelta(days=g)) for g in (-gap,gap)]
            possible = [s for s in both if s[:7]==d[:7] and s in dates and s not in events and s not in picks]
            if possible:
                chosen = possible[0]
                picks[d] = (d,"outlier")
                picks[chosen] = (d,"matched")
                break
        else:
            raise ValueError(d)
    pairs = {r["day"]:(r["pair"],r["group"]) for r in read(agenda/"pairs.csv")}
    demand(pairs==picks and len(pairs)==2*len(events),"controls")
    series = {(r["day"],r["kind"]):r for r in read(report/"combined.csv")}
    for table in (OLD/"exposure-files.csv",extra):
        for r in read(table):
            d,k = r["day"],r["kind"]
            x = series[d,k]
            demand((x["pair"],x["group"])==picks[d]==(r["pair"],r["group"]),"source role")
            if k=="trades":
                demand(dates[d]["records"]==x["records"] and r["sha256"]==dates[d]["sha256"],"print volume")
            if k=="1m":
                demand(dates[d]["minutes"]==x["records"] and int(x["mismatch"])==0,"minute count")
    demand(len(series)==len(picks)*3,"triples")
    ids,changed,blank = set(),defaultdict(Counter),defaultdict(Counter)
    def timestamp(row):
        d = datetime.fromtimestamp(int(row["at"])/1000,timezone.utc).date().isoformat()
        demand(row["day"]==d and d in picks,d)
        return d
    for r in read(report/"discrepancies.csv"):
        d = timestamp(r)
        demand(r["at"] not in ids,"duplicate difference")
        ids.add(r["at"])
        diff = {k for k in ("open","high","low","close","quantity","buy","trades")
                if r["raw_"+k]!=r["kline_"+k]}
        demand(bool(diff),"equal row")
        changed[d].update(mismatch=1,ohlc=int(bool({"open","high","low","close"}&diff)),
                          volume=int("quantity" in diff),buy=int("buy" in diff),
                          trade_count=int("trades" in diff),count_difference=int(r["raw_trades"])-int(r["kline_trades"]))
    for r in read(report/"blank.csv"):
        d = timestamp(r)
        for k in ("trades","aggTrades","1m","month"):
            blank[d][k] += int(int(r[k+"_rows"])==0)
        demand(r["1m_rows"]==r["month_rows"],d)
    for d in picks:
        demand(int(dates[d]["empty"])==blank[d]["month"],d)
        for k in ("1m","trades","aggTrades"):
            demand(int(series[d,k]["empty"])==blank[d][k],(d,k))
        for k in ("mismatch","ohlc","volume","buy","trade_count","count_difference"):
            demand(changed[d][k]==int(series[d,"trades"][k]),(d,k))
    output(dict(utc_dates=len(dates),events=len(events),controls=len(events),files=len(series),
                changed_minutes=len(ids),disagreements=0),dest)


if __name__=="__main__":
    {"raw":raw,"check":audit}[sys.argv[1]](*map(Path,sys.argv[2:]))
