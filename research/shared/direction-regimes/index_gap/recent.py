"""Minimal public-data test of the recent six-month bottleneck. Python stdlib and curl."""
import argparse
from collections import Counter
import csv
from datetime import datetime,timezone
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parent
UM="https://data.binance.vision/data/futures/um/"
STEP=60000


def require(condition,why):
    if not condition:
        raise ValueError(why)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def fetch(url):
    require(url.startswith(UM) and ".." not in url,"public data origin")
    return subprocess.check_output(["curl","-q","--proto","=https","-fsS","--retry","3","--max-time","180",url])


def archive(row,url,local):
    require(row["url"]==url,"source URL")
    if local:
        raw=local.read_bytes()
    else:
        h,name=fetch(url+".CHECKSUM").decode().split()
        require(name.lstrip("*")==url.split("/")[-1] and h==row["sha256"],"official digest")
        raw=fetch(url)
    require(sha256(raw).hexdigest()==row["sha256"],"changed market file "+url)
    return raw


def cents(s):
    x=Decimal(s)*100
    require(int(x)==x and x>0,"inexact tick")
    return int(x)


def minute_data(needed,folder,stats):
    sources={q["month"]:q for q in read(ROOT.parent/"sources.csv") if q["tag"]=="perp"}
    bars={}
    for i in range(6,12):
        month=f"2026-{i:02d}"
        name=f"BTCUSDT-1m-{month}"
        url=UM+"monthly/klines/BTCUSDT/1m/"+name+".zip"
        payload=archive(sources[month],url,folder/("perp-"+month+".zip") if folder else None)
        stats["bytes"]+=len(payload)
        with ZipFile(io.BytesIO(payload)) as z:
            require(z.namelist()==[name+".csv"],month)
            with z.open(name+".csv") as member:
                for row in csv.reader(io.TextIOWrapper(member,encoding="utf-8")):
                    if row[0]=="open_time":
                        continue
                    t=int(row[0])
                    if t in needed:
                        require(t not in bars and int(row[6])==t+STEP-1 and int(row[8])>0,"incomplete minute")
                        bars[t]=tuple(map(cents,row[1:4]))
    require(bars.keys()==needed,"unavailable minutes")
    return bars


def resolve(conflicts,folder,stats):
    """A minute crossing both sides needs the tape, not an OHLC ordering convention."""
    by_day={q["date"]:q for q in read(ROOT.parent/"onset_clock/days.csv")}
    output={}
    for day in sorted({datetime.fromtimestamp(v[0]/1000,timezone.utc).date().isoformat()
                       for v in conflicts.values()}):
        name="BTCUSDT-trades-"+day
        data=archive(by_day[day],UM+"daily/trades/BTCUSDT/"+name+".zip",folder/(day+".zip") if folder else None)
        stats["bytes"]+=len(data)
        stats["trades_days"]+=1
        targets={v[0] for v in conflicts.values()}
        records=[]
        with ZipFile(io.BytesIO(data)) as z:
            require(z.namelist()==[name+".csv"],day)
            with z.open(name+".csv") as f:
                for row in f:
                    if row.startswith(b"id,"):
                        continue
                    key,price,_,_,ms,_=row.split(b",")
                    stamp=int(ms)
                    if stamp-stamp%STEP in targets:
                        records.append((stamp,int(key),cents(price.decode())))
        require(records and sorted(records)==records,"trade sequence")
        for key,(start,p) in conflicts.items():
            prices=[(s,q) for s,_,q in records if start<=s<start+STEP]
            if not prices:
                continue
            up=next(s for s,q in prices if 500*q>=501*p)
            down=next(s for s,q in prices if 500*q<=499*p)
            output[key]=(up,down,int(up//1000<down//1000)-int(down//1000<up//1000))
    require(output.keys()==conflicts.keys(),"unresolved double touch")
    return output


def run(months,trades):
    # Reconstruct the entire calendar before discarding the older period.
    original=[r for r in read(ROOT.parent/"onset_clock/locked/selected.csv") if r["clock"] in ("K","V","C")]
    offer={}
    for r in original:
        t,d=int(r["t"]),int(r["direction"])
        require(offer.setdefault(t,d)==d and d in (-1,1),"conflicting signs")
    cutoff=0
    recent={}
    for t in sorted(offer):
        if t>=cutoff:
            cutoff=t+60*STEP
            if t>=1780272000000:
                require(t<1796083200000,"outside test")
                recent[t]=offer[t]
    require(len(recent)==250,"recent slots")
    needed={t+STEP*m for t in recent for m in range(3,37)}
    stats=Counter()
    bars=minute_data(needed,months,stats)
    conflicts={}
    side={}
    for t in recent:
        for wait in (2,5):
            base=t+(wait+1)*STEP
            px=bars[base][0]
            side[t,wait]=0
            for stamp in range(base,base+30*STEP,STEP):
                _,hi,lo=bars[stamp]
                a,b=500*hi>=501*px,500*lo<=499*px
                if a or b:
                    if a and b:
                        conflicts[t,wait]=(stamp,px)
                    else:
                        side[t,wait]=int(a)-int(b)
                    break
    tape=resolve(conflicts,trades,stats)
    detail=[]
    for (t,wait),(up,down,sign) in tape.items():
        side[t,wait]=sign
        detail.append(dict(t=t,wait=wait,up_ms=up,down_ms=down,side=sign))
    evidence=[]
    for wait in (2,5):
        end=first=opposite=0
        for t,d in recent.items():
            a=t+(wait+1)*STEP
            end+=int((bars[a+30*STEP][0]-bars[a][0])*d>0)
            first+=int(side[t,wait]==d)
            opposite+=int(side[t,wait]==-d)
        evidence.append(dict(minutes_after_decision=wait,right=end,first=first,opposite=opposite,
                             no_decision=len(recent)-first-opposite,shortfall=max(84-first,0)))
    return dict(months=6,slots=len(recent),target=120,required=84,minutes=len(bars),archives=6+stats["trades_days"],
                bytes=stats["bytes"],per_lag=evidence,ambiguous=detail,
                fixed_sign_ceiling=10*min(e["first"] for e in evidence)//7)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--months",type=Path)
    parser.add_argument("--trades",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    data=run(args.months,args.trades)
    rendered=json.dumps(data,indent=2,sort_keys=True)+"\n"
    if args.out:
        with args.out.open("x") as f:
            f.write(rendered)
    print(rendered,end="")
