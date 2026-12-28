"""Direct trade-by-trade cross-check for a chosen public day. Standard library plus curl."""
import argparse
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
BASE = "https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/"
K = (90,180,210,270,330,360,390)


def require(x,message):
    if not x:
        raise ValueError(message)


def rows(path):
    with (gzip.open(path,"rt") if path.suffix==".gz" else path.open()) as f:
        return list(csv.DictReader(f))


def catalog():
    data = rows(HERE/"days.csv")
    by_day = {r["date"]:r for r in data}
    require(len(data)==len(by_day)==782 and sorted(by_day)==list(by_day),"registered days")
    return by_day


def boundaries(days):
    """Check the first and last dates plus every pair straddling an offset change."""
    a = list(days)
    keep = {a[0],a[-1]}
    for d,f in zip(a[:-1],a[1:],strict=True):
        if days[d]["first_utc_second"]!=days[f]["first_utc_second"]:
            keep.update((d,f))
    require(len(keep)==14,"unexpected DST spans")
    return sorted(keep)


def get(link):
    return subprocess.check_output(["curl","-q","--proto","=https","--fail","--silent",
                                    "--show-error","--retry","3","--max-time","180",link])


def load(day,meta,local=None):
    name = "BTCUSDT-trades-"+day+".zip"
    url = BASE+name
    require(url==meta["url"],"source")
    if local is None:
        proof = get(url+".CHECKSUM").decode().split()
        require(len(proof)==2 and proof[1].lstrip("*")==name and proof[0]==meta["sha256"],
                "public digest changed")
        raw = get(url)
    else:
        raw = Path(local).read_bytes()
    require(sha256(raw).hexdigest()==meta["sha256"],"archive SHA-256")
    return raw


def schedule(day,meta):
    local = ZoneInfo("America/New_York")
    earlier = datetime.fromisoformat(day+"T14:49").replace(tzinfo=local)
    midnight = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    times = [earlier,earlier+timedelta(hours=1)]
    require(earlier.weekday()<5 and int(meta["seconds"])==4440,"session")
    for item,field in zip(times,("first_utc_second","second_utc_second"),strict=True):
        require((item-midnight).total_seconds()==int(meta[field]),"clock")
    return [int(t.timestamp())*1000 for t in times]


def scan(raw,day,times):
    # No one-second table or decoder. Retain only the original orders of individual prints.
    start = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()*1000)
    windows = {t:[] for t in times}
    number = used = gaps = last = latest = 0
    with ZipFile(io.BytesIO(raw)) as z:
        name = "BTCUSDT-trades-"+day+".csv"
        require(z.namelist()==[name],"single member")
        with z.open(name) as trades:
            for line in trades:
                if not number and line.startswith(b"id,"):
                    continue
                key,price,_,_,ms,side = line.split(b",")
                stamp,oid = int(ms),int(key)
                require(oid>last and stamp>=latest and start<=stamp<start+86400000,"timeline")
                gap = bool(number and oid!=last+1)
                number += 1
                gaps += gap
                last,latest = oid,stamp
                t = times[int(stamp>=times[1]-60000)]
                if t-60000<=stamp<t+2220000:
                    scaled = Decimal(price.decode())*100
                    px = int(scaled)
                    flag = side.strip().lower()
                    require(px==scaled and px>0 and flag in (b"true",b"false",b"1",b"0"),"trade")
                    windows[t].append((stamp,px,flag in (b"true",b"1"),gap))
                    used += stamp>=t
    return windows,dict(bytes=len(raw),records=number,jumps=gaps,selected=used)


def touch(trades,left,right,ref):
    if not ref:
        return -1,0
    j = bisect_left(trades,(left,))
    first,sign = -1,0
    while j<len(trades):
        ms,px,_,_ = trades[j]
        sec = (ms-left)//1000
        if ms>=right or (first>=0 and sec>first):
            break
        j += 1
        if 500*abs(px-ref)<ref:
            continue
        side = 1 if px>ref else -1
        if first<0:
            first,sign = sec,side
        elif side!=sign:
            return first,0
    return first,sign


def lookup(trades,left,side):
    j = bisect_left(trades,(left,))
    limit = left+10000
    price = stamp = 0
    jumped = False
    while j<len(trades) and trades[j][0]<limit:
        ms,px,sell,gap = trades[j]
        jumped |= gap
        if not stamp and (side is None or sell==side):
            price,stamp = px,ms
            # A gap on any print in the first active second affects its quality flag.
            limit = (ms//1000+1)*1000
        j += 1
    return price,stamp,int(jumped)


def check_window(t,trades,expected,quality):
    def previous(edge):
        idx = bisect_left(trades,(edge,))-1
        return trades[idx][1] if idx>=0 and trades[idx][0]>=edge-60000 else 0
    prior,fresh = [int(quality[k]) for k in ("prior_close","refresh_close")]
    diff = int(previous(t)!=prior)+int(previous(t+300000)!=fresh)
    output = []
    jumps = [m for m,_,_,gap in trades if gap and m>=t]
    for lag in K:
        left = t+lag*1000
        right = left+1800000
        values = dict(t=t,lag=lag,gap_path=int(bool(jumps and jumps[0]<right)))
        for tag,b in (("entry",left),("end",right)):
            for suffix,side in (("",None),("_sell",True),("_buy",False)):
                k = tag+suffix
                values[k],values[k+"_ms"],values[k+"_gap"] = lookup(trades,b,side)
        values["pre_sec"] = touch(trades,t,left,prior)[0]
        values["hit_sec"],values["first_side"] = touch(trades,left,right,values["entry"])
        values["refresh_pre_sec"] = touch(trades,t+300000,left,fresh)[0] if lag==390 else -1
        row = expected.pop((t,lag))
        require(values==row,(t,lag,[key for key in row if values.get(key)!=row[key]]))
        if lag in (180,360):
            output.append({name:values[name] for name in
                           ("t","lag","entry","entry_ms","end","end_ms","hit_sec","first_side","pre_sec")})
    return diff,output


def verify(task):
    day,location,market,tape = task
    meta = catalog()[day]
    times = schedule(day,meta)
    windows,stats = scan(load(day,meta,location),day,times)
    summary, = [r for r in rows(tape) if r["date"]==day]
    require(all(int(summary[k])==v for k,v in stats.items()),"tape counts")
    quality = {int(r["t"]):r for r in rows(market/"quality.csv") if int(r["t"]) in times}
    expected = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()}
                for r in rows(market/"quotes.csv.gz") if int(r["t"]) in times}
    require(len(expected)==14 and len(quality)==2,"paired quotes")
    diff,answers = 0,[]
    for t in times:
        changes,subset = check_window(t,windows[t],expected,quality[t])
        diff += changes
        answers.extend(subset)
    require(not expected,"unverified delays")
    return dict(day=day,**stats,quotes=14,checked_prices=84,anchor_differences=diff,main=answers)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("date",help="YYYY-MM-DD or boundaries for the 14 offset checks")
    p.add_argument("--zip",type=Path,help="single-day ZIP already obtained from Binance")
    p.add_argument("--market",type=Path,default=HERE/"market")
    p.add_argument("--tape",type=Path,default=HERE/"tape.csv")
    p.add_argument("--out",type=Path)
    a = p.parse_args()
    calendar = catalog()
    if a.date=="boundaries":
        require(a.zip is None,"single day only")
        tasks = [(d,None,a.market,a.tape) for d in boundaries(calendar)]
        with ProcessPoolExecutor(3) as pool:
            replies = list(pool.map(verify,tasks))
    else:
        require(a.date in calendar,"not a registered date")
        replies = [verify((a.date,a.zip,a.market,a.tape))]
    sums = {k:sum(d[k] for d in replies) for k in
            ("bytes","records","selected","quotes","checked_prices","anchor_differences")}
    report = dict(days=len(replies),**sums,dates=replies)
    if a.out:
        with a.out.open("x") as f:
            json.dump(report,f,sort_keys=True,indent=2)
            f.write("\n")
        print(len(replies),sums)
    else:
        print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
