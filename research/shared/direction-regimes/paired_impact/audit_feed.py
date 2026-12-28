"""Independent UTC-keyed reconstruction. No feature/model or production reader imports."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import date
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np


HOME = Path(__file__).resolve().parent
PREV = HOME.parent/"onset_clock"
N = 86400


def require(x,reason):
    if not x:
        raise ValueError(reason)


def table(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def start(day):
    return (date.fromisoformat(day)-date(1970,1,1)).days*N


def fixed(value,k):
    d = Decimal(value.decode())*k
    i = int(d)
    require(i==d,"loss of precision")
    return i


def spot_part(job):
    folder,row,need = job
    day = row["day"]
    file = folder/("BTCUSDT-1s-"+day+".zip")
    label = file.with_suffix(".zip.CHECKSUM").read_text().split()
    require(label[0]==row["sha256"]==sha256(file.read_bytes()).hexdigest() and
            label[1].lstrip("*")==file.name,day)
    wanted = set(need)
    require(len(wanted)<=int(row["seconds"]),"requested seconds")
    first = start(day)
    prev = -1
    result = {}
    step = None
    with ZipFile(file) as z, z.open(file.stem+".csv") as f:
        # Resolve individual exchange stamps. Do not assume the k-th CSV row is second k.
        for i,line in enumerate(f):
            when,_,body = line.partition(b",")
            if not i and not when.isdigit():
                continue
            raw = int(when)
            if step is None:
                step = 1000 if raw//1000-first in range(N) else 1000000
            t,r = divmod(raw,step)
            require(t>prev and not r and first<=t<first+N,"spot UTC order")
            prev = t
            if t not in wanted:
                continue
            flds = body.rstrip().split(b",")
            require(int(flds[5])==raw+step-1 and len(flds)==11,"end stamp")
            if any(not c or c.lower()==b"nan" for c in flds):
                continue
            trades = int(flds[7])
            px = [fixed(v,100) if trades else 0 for v in flds[:4]]
            amount,buy = (fixed(flds[k],100_000_000) for k in (4,8))
            result[t] = px+[amount,buy,trades]
    return day,result


def run(cash,perp,manifest,source,minutes,out):
    roster = table(PREV/"locked/selected.csv")
    actual = sorted({int(r["t"])//1000 for r in roster})
    require(len(actual)==2667 and len(roster)==3203,"universe")
    targets = defaultdict(dict)
    for i,t in enumerate(actual):
        for j in range(80):
            at = t+j
            targets[at//N].setdefault(at,[]).append((i,j))
    a = np.full((len(actual),80,2,7),-1,dtype="<i8")
    tape = {r["date"]:r for r in table(PREV/"tape.csv")}
    seg = defaultdict(set)
    for r in roster:
        seg[int(r["t"])//1000].add(r["clock"])
    with gzip.open(PREV/"locked/states.csv.gz","rt") as f:
        for r in csv.DictReader(f):
            if r["reason"]=="cooldown":
                seg[int(r["t"])//1000].add(r["clock"])
    # Merge intervals in absolute seconds, then slice exactly at UTC midnight.
    spans = []
    for t in sorted(seg):
        if spans and t<=spans[-1][1]:
            spans[-1][1] = t+2220
        else:
            spans.append([t,t+2220])
    layout = defaultdict(list)
    for a0,b0 in spans:
        while a0<b0:
            until = min(b0,(a0//N+1)*N)
            layout[a0//N].append((a0,until))
            a0 = until
    for day,r in tape.items():
        key = start(day)//N
        with np.load(perp/(day+".npz"),allow_pickle=False) as raw:
            bars = raw["x"]
        require(sha256(bars.tobytes()).hexdigest()==r["decimal_sha"]==r["seconds_sha"],day)
        pos = 0
        for left,right in layout[key]:
            for at,indices in targets.get(key,{}).items():
                if left<=at<right:
                    v = bars[pos+at-left]
                    require(not v[7] or v[0]//1000==at,"perp second key")
                    for i,j in indices:
                        a[i,j,0] = [v[1],v[2],v[3],v[4],v[5]+v[6],v[5],v[7]]
            pos += right-left
        require(pos==len(bars),"unmatched archive schedule")
    archive = table(manifest)
    require(sorted(targets)==sorted(start(r["day"])//N for r in archive),"day keys")
    jobs = [(cash,r,list(targets[start(r["day"])//N])) for r in archive if r["status"]=="ok"]
    with ProcessPoolExecutor(max_workers=3) as pool:
        for n,(day,bars) in enumerate(pool.map(spot_part,jobs),1):
            for t,v in bars.items():
                for i,j in targets[t//N][t]:
                    a[i,j,1] = v
            if n%125==0:
                print("re-read",n,flush=True)
    with gzip.open(source/"paired.npy.gz","rb") as f:
        expected = np.load(f,allow_pickle=False)
    np.testing.assert_array_equal(a,expected)
    p = np.load(minutes/"perp.npy",mmap_mode="r")
    history = table(source/"history.csv")
    hist = {int(r["t"]):r for r in table(source/"past.csv")}
    ntrain = 0
    for t,r in zip(actual,history,strict=True):
        i = (t-start("2021-12-01"))//60
        vals = [p[i-j,3] for j in (0,1,15,60)]
        require(int(r["t"])==t*1000 and vals==[int(r[k]) for k in ("close","before1","before15","before60")],
                "pre-decision close")
        require((r["minute_ok"]=="True")==bool(min(vals)>0 and p[i,4]>0),"minute validity")
        if t+37*60<=start("2026-06-01")-N:
            h = hist[t*1000]
            require(all(int(h["open"+str(k)])==p[i+k,0] for k in (3,33,6,36)),"label open")
            require((h["active"]=="True")==bool(min(p[i:i+37,4])>0),"active range")
            ntrain+=1
    require(len(hist)==ntrain,"unexpected training input")
    report = dict(full_perp_pins=len(tape),raw_spot_files=len(jobs),unique_times=len(history),
                  rows_past=ntrain,rows_per_venue=int(len(a)*80),cells=int(a.size),
                  seconds_hash=sha256(a.tobytes()).hexdigest(),mismatches=0)
    with out.open("x") as f:
        json.dump(report,f,indent=2,sort_keys=True)
        f.write("\n")
    print(report)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
