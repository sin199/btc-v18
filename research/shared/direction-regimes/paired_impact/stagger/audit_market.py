"""Recover UTC-minute paths and compare all entry/end prices and first-touch labels."""
from hashlib import sha256
from pathlib import Path
import sys
import json
import numpy as np
from onset_clock.audit_market import aggregate,seen,breach
from ..independent import HOME,OLD,demand,read,output,verify_files
from ..audit_probes import chunks,decode

S = HOME/"stagger"
MIN = 60000
START = 1638316800000
DAY = 1440*MIN


def check(data,raw,proofs,tape,folder,out):
    verify_files(HOME,"STAGGER")
    verify_files(HOME,"STAGGER_DAYS")
    f = data/"perp.npy"
    pin = json.loads((OLD/"months.json").read_text())["hashes"]["perp.npy"]
    demand(sha256(f.read_bytes()).hexdigest()==pin,"minute check")
    book = np.load(f,allow_pickle=False,mmap_mode="r")
    ids = [int(r["t"]) for r in read(S/"locked/selected.csv") if r["clock"] in {"L","R"}]
    requests = chunks(ids)
    stamps = {r["date"]:r for r in read(tape)}
    signed = {r["date"]:r for r in read(S/"days.csv")}
    demand(len(ids)==1097 and requests.keys()==signed.keys()==stamps.keys(),"date set")
    bars,exceptions,days = {},{},{}
    for day,slots in requests.items():
        checksum,filename = (proofs/(day+".CHECKSUM")).read_text().split()
        demand(filename.lstrip("*")=="BTCUSDT-trades-"+day+".zip" and
               signed[day]["sha256"]==stamps[day]["sha256"]==checksum,day)
        path = decode(day,slots,raw,stamps[day])
        begin = (slots[0]//86400)*DAY
        i = (begin-START)//MIN
        record_count = int(stamps[day]["records"])
        total = int(book[i:i+1440,6].sum())
        days[begin] = (record_count,total,record_count-total)
        for t,x in zip(slots,path,strict=True):
            ms = t*1000
            bars[ms] = x
            printed = aggregate(x)
            candle = book[(ms-START)//MIN]
            if tuple(printed)!=tuple(candle):
                exceptions[ms] = tuple(printed)+tuple(candle)
    diff = {int(r["at"]):tuple(int(x) for k,x in r.items() if k!="at")
            for r in read(folder/"differences.csv")}
    totals = {int(r["utc"]):(int(r["raw"]),int(r["minutes"]),int(r["difference"]))
              for r in read(folder/"totals.csv")}
    demand(exceptions==diff and days==totals,"archive to minute mismatch list")
    quotes = {(int(r["t"]),int(r["lag"])):{k:int(y) for k,y in r.items()}
              for r in read(folder/"quotes.csv.gz")}
    quality = {int(r["t"]):{k:int(y) for k,y in r.items()} for r in read(folder/"quality.csv.gz")}
    marks = paths = midnights = jump_start = 0
    for anchor in ids:
        keys = [anchor+MIN*m for m in range(37)]
        whole = np.vstack([bars[key] for key in keys])
        prior = book[(anchor-START)//MIN-1,3]
        absent = False
        for lag in (180,210,270,360,390):
            r = quotes.pop((anchor,lag))
            for k,start in [("entry",lag),("end",lag+1800)]:
                for suffix,col in [("",0),("_buy",9),("_sell",11)]:
                    v = seen(whole,start,col)
                    expect = tuple(r[k+suffix+field] for field in ("","_ms","_gap"))
                    demand(v==expect,(anchor,lag,k,suffix))
                    marks += 1
                    if col==0:
                        absent |= v[0]==0
                        jump_start += int(v[2]>0)
            before = breach(whole[:lag],prior)
            after = breach(whole[lag:lag+1800],r["entry"])
            demand((before[0],*after)==(r["pre_sec"],r["hit_sec"],r["first_side"]),anchor)
            demand(bool(whole[:lag+1800,13].any())==bool(r["gap_path"]),anchor)
            paths += 2
        day1,day2 = keys[0]//DAY*DAY,keys[-1]//DAY*DAY
        midnights += day1!=day2
        discrepancy = sum(k in diff for k in keys)
        a,b = days[day1][-1],days[day2][-1]
        expected = dict(t=anchor,prior_close=prior,day_difference=a,last_day_difference=b,
            mismatches=discrepancy,trigger_mismatch=int(anchor in diff),missing=int(absent),
            observed=int(whole[:,7].sum()),gaps=int(whole[:,13].sum()),flag=int(bool(a or b or absent or discrepancy)),
            empty_minutes=int(sum(book[(k-START)//MIN,4]==0 for k in keys)))
        demand(quality.pop(anchor)==expected,("flags",anchor))
    demand(not quality and not quotes,"extra rows")
    output(dict(references=marks,first_print_id_flags=jump_start,barrier_checks=paths,anchors=len(ids),
           days=len(days),unique_minutes=len(bars),cross_midnight=midnights,
           source_minute_differences=len(exceptions),audit_differences=0),out)


if __name__=="__main__":
    check(*map(Path,sys.argv[1:]))
