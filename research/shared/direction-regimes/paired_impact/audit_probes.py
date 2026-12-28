"""Find short-window marks directly by day/minute/second, without the extraction arrays."""
from collections import defaultdict
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import json
import sys
import numpy as np
from .independent import HOME,OLD,DIRECT,read,output,demand,verify_files


def chunks(stamps):
    ask = defaultdict(set)
    for t in stamps:
        for offset in range(0,2220,60):
            minute = t//1000+offset
            day = datetime.fromtimestamp(minute,timezone.utc).date().isoformat()
            ask[day].add(minute)
    return {day:sorted(slots) for day,slots in ask.items()}


def decode(day,minutes,cache,record):
    with np.load(cache/(day+".npz"),allow_pickle=False) as file:
        a,meta = file["x"],json.loads(str(file["info"]))
    demand(a.shape==(len(minutes)*60,14) and meta["date"]==day,day)
    demand(sha256(a.tobytes()).hexdigest()==record["seconds_sha"]==record["decimal_sha"] and
           all(str(meta[k])==record[k] for k in record),day)
    paths = a.reshape(len(minutes),60,14)
    idx = np.asarray(minutes)[:,None]+np.arange(60)
    for c in [0,9,11]:
        stamp = paths[:,:,c]
        demand(np.all((stamp==0)|(stamp//1000==idx)) and
               np.array_equal(stamp==0,paths[:,:,c+1]==0),day)
    return paths


def run(cache,out):
    verify_files(OLD,"REVIEW")
    verify_files(HOME,"RESULTS")
    all_t = {int(r["t"]) for r in read(OLD/"locked/selected.csv")}
    all_t.update(int(r["t"]) for r in read(OLD/"locked/states.csv.gz") if r["reason"]=="cooldown")
    schedule = chunks(all_t)
    target = {int(r["t"]) for r in read(HOME/"locked/votes.csv.gz") if r["clock"]=="K"}
    offsets = {x+y for x in (90,180,360) for y in (0,10,30,60,120,300,900,1800)}
    wanted = {(t,k) for t in target for k in offsets}
    probes = {(int(r["t"]),int(r["sec"])):tuple(int(r[x]) for x in ("ms","price","id_jump"))
              for r in read(DIRECT/"probes.csv.gz")}
    demand(wanted==set(probes),"requested range")
    by_min = defaultdict(list)
    for t,k in wanted:
        sec = t//1000+k
        by_min[sec-sec%60].append((t,k,sec%60))
    stamps = {r["date"]:r for r in read(OLD/"tape.csv")}
    n = empty = flagged = 0
    for day,minutes in schedule.items():
        values = decode(day,minutes,cache,stamps[day])
        for minute,path in zip(minutes,values,strict=True):
            for t,k,start in by_min.pop(minute,[]):
                demand(start<=50,"unhandled crossed reference")
                jump = 0
                ms = px = 0
                for second in path[start:start+10]:
                    jump |= int(second[13]>0)
                    if second[0]:
                        ms,px = second[:2]
                        break
                demand(probes[t,k]==(ms,px,jump),(t,k))
                n += 1
                empty += int(ms==0)
                flagged += jump
    demand(not by_min and n==len(wanted),"lost minute")
    output(dict(days=len(stamps),marks=n,no_price=empty,identifier_flag=flagged,mismatches=0),out)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
