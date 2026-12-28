"""Check all 2020 and 2021 directions via UTC arithmetic and individual text records."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile
import calendar
import csv
import sys

from ..design import verify, check, dump
from .sources import files

MIN = 60000


def roster():
    day = date(2020,1,1)
    while day < date(2021,12,1):
        if day.weekday()<5:
            march,nov = [date(day.year,m,1) for m in (3,11)]
            start = march+timedelta(days=13-march.weekday())
            end = nov+timedelta(days=6-nov.weekday())
            offset = 4 if start<=day<end else 5
            epoch = (day-date(1970,1,1)).days*86400000
            for h in (14,15):
                yield str(day),str(h)+":50",epoch+MIN*((h+offset)*60+49)
        day += timedelta(days=1)


def records(path):
    with path.open() as f:
        yield from csv.DictReader(f)


def check_bars(cache,kind,m,needed,ref):
    n = bad = zeros = backwards = 0
    selected = {}
    y,mo = map(int,m.split("-"))
    slots = 1440*calendar.monthrange(y,mo)[1]
    epoch = (date(y,mo,1)-date(1970,1,1)).days*86400000
    last = -1
    with ZipFile(cache/(kind+"-"+m+".zip")) as arc:
        with arc.open("BTCUSDT-1m-"+m+".csv") as f:
            for raw in f:
                if not n and not raw[:1].isdigit():
                    continue
                row = raw.split(b",")
                stamp,end = int(row[0]),int(row[6])
                check(epoch<=stamp<epoch+slots*MIN and stamp%MIN==0 and stamp>last,"UTC index")
                last = stamp
                full = end==stamp+59999
                empty = int(row[8])==0
                if stamp in needed:
                    check((Decimal(row[5].decode())==0)==empty,"volume and print count")
                    selected[stamp] = (int(Decimal(row[1].decode())*100),
                                       int(Decimal(row[4].decode())*100),full and not empty)
                n += 1
                zeros += empty
                bad += not full
                backwards += end<stamp
    for col,value in dict(rows=n,absent=slots-n,zero=zeros,partial=bad,backwards=backwards).items():
        check(int(ref[col])==value,(m,kind,col))
    return selected


def run(cache,locked,dest):
    verify("HISTORY_LOCK","HISTORY_INPUT_CODE")
    files(cache)
    schedule = list(roster())
    wanted = {t-i*MIN for _,_,t in schedule for i in range(50)}
    ref = {(r["market"],r["month"]):r for r in records(locked/"months.csv")}
    price,spot = {},{}
    months = sorted({day[:7] for day,_,_ in schedule})
    settlements = {int(x["at"]):Decimal(x["rate"]) for x in records(locked/"settlements.csv")}
    due = len(settlements)
    times = {t for _,_,t in schedule}
    for m in months:
        for kind,tape in (("perp",price),("spot",spot)):
            tape.update(check_bars(cache,kind,m,wanted,ref.pop((kind,m))))
        with ZipFile(cache/("fee-"+m+".zip")) as z:
            with z.open("BTCUSDT-fundingRate-"+m+".csv") as f:
                for raw in f:
                    if raw.startswith(b"calc_time"):
                        continue
                    tm,h,r = raw.split(b",")
                    k = int(tm)
                    check(int(h)==8 and abs(settlements.pop(k)-Decimal(r.decode()))<Decimal("1e-14"),
                          "settlement time and price")
                    check(all(not t<=k<t+37*MIN for t in times),"overlap")
    n = up = down = 0
    for (day,clock,t),r in zip(schedule,records(locked/"calls.csv"),strict=True):
        check((r["day"],r["clock"],int(r["t"]))==(day,clock,t),"calendar mismatch")
        now = [t-j*MIN for j in range(49,-1,-1)]
        a = sum(price.get(u,(0,0,False))[2] for u in now)
        b = sum(spot.get(u,(0,0,False))[2] for u in now[:-2])
        first = price.get(now[0],(0,))[0]
        end = price.get(t,(0,0))[1]
        prior = price.get(t-MIN,(0,0))[1]
        sign = int(end<first)-int(end>first) if a+b==98 else 0
        for k,v in dict(perp=a,spot=b,first_open=first,close=end,prior=prior,side=sign).items():
            check(int(r[k])==v,(day,k,v))
        n += 1
        up += sign==1
        down += sign==-1
    check(len(months)==23 and not settlements and not ref and n==1000 and due==2100,"coverage")
    stats = dict(slots=n,up=up,down=down,silent=n-up-down,archives=len(months)*3,
                 funding_times=due,crossings=0,errors=0)
    dump(stats,dest)
    print(stats)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
