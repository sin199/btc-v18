"""Decode a sealed archive on a fixed UTC grid, without fetching replacement prices."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from math import isfinite
from pathlib import Path
import sys

import numpy as np

from collect import START, TEST, END, DAY, H, F, M, endpoint, usable

N = (END-START)//F


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def table(path, columns, rows):
    with path.open("xb") as raw:
        stream = (gzip.GzipFile(filename="",fileobj=raw,mode="wb",mtime=0)
                  if path.suffix==".gz" else raw)
        with io.TextIOWrapper(stream, encoding="utf-8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(columns.split())
            writer.writerows(rows)


def emit(path, content):
    with path.open("x") as f:
        json.dump(content,f,sort_keys=True,indent=2,allow_nan=False)
        f.write("\n")


def records(path):
    with (gzip.open if path.suffix==".gz" else open)(path,"rt") as f:
        yield from csv.DictReader(f)


def load(path):
    data = {"minute":{}, "swap":{}}
    pages = {endpoint(k,t+span,span//step):(k,t,t+span,step)
             for k,span,step in (("minute",4*H,M),("swap",DAY,F))
             for t in range(START,END,span)}
    status = Counter()
    requested = set()
    with gzip.open(path) as f:
        for line in f:
            req = json.loads(line)
            kind,lo,hi,step = pages[req["url"]]
            status[f"{kind}_{req['status']}"] += 1
            assert req["end_ns"] >= req["start_ns"]
            if kind=="minute":
                requested.add(lo)
            if req["exit"] or req["status"]!=200:
                continue
            body = req["body"]
            assert sha256(body.encode()).hexdigest()==req["sha256"]
            try:
                response = json.loads(body)
            except ValueError:
                continue
            if response.get("code")!="0":
                continue
            rows = response["data"]
            if rows:
                low = min(int(r[0]) for r in rows)
                if low>lo:
                    pages[endpoint(kind,low,(low-lo)//step)] = kind,lo,low,step
            for r in rows:
                t = int(r[0])
                assert lo<=t<hi and t%step==0
                # Repeated timestamp: reject both copies even if identical.
                data[kind][t] = None if t in data[kind] else r
    return data["swap"],data["minute"],requested,status


def aggregate(minutes):
    if len(minutes)!=5 or not all(r and usable(r) for r in minutes):
        return None
    x = np.asarray([r[1:8] for r in minutes],dtype=float)
    return np.r_[x[0,0],x[:,1].max(),x[:,2].min(),x[-1,3],x[:,4:].sum(0)]


def repair(source, alternative):
    if source is None:  # explicit duplicate
        return None,"duplicate"
    if alternative is None:
        return None,"no_full_minute_set"
    if source:
        try:
            o,h,l,c = map(float,source[1:5])
            if (isfinite(h) and 0<l<=min(o,c)<=max(o,c)<=h
                    and tuple(alternative[:4])!=(o,h,l,c)):
                return None,"price_conflict"
        except (TypeError,ValueError):
            pass
    return alternative,"minutes"


def rebuild(path):
    swap,minute,requested,status = load(path)
    audit = {t+(d%6)*4*H for d,t in enumerate(range(START,END,DAY))}
    required = {t-t%(4*H) for t in range(START,END,F)
                if not swap.get(t) or not usable(swap[t])}
    assert requested == audit | required
    a = np.full((N,7),np.nan)
    repairs = []
    control = []
    for i,t in enumerate(range(START,END,F)):
        r = swap.get(t,[])
        masked = (t-t%(4*H)) in audit
        if r and usable(r):
            a[i] = r[1:8]
            if not masked:
                continue
            other = aggregate([minute.get(t+j*M) for j in range(5)])
            control.append((t,int(other is not None),
                            None if other is None else int(np.array_equal(a[i,:4],other[:4])),
                            None if other is None else other[5]-a[i,5]))
        else:
            other = aggregate([minute.get(t+j*M) for j in range(5)])
            patch,why = repair(r,other)
            original = "duplicate" if r is None else "bad_row" if r else "missing"
            if patch is not None:
                a[i] = patch
            repairs.append((t,original,why))
    return a,repairs,control,dict(status)


def feature_mask(a):
    ok = np.isfinite(a[:,0])
    p = np.r_[0,ok.cumsum()]
    z = np.arange(288,N,12)
    return ((p[z]-p[z-12]==12) & (p[z]-p[z-288]>=.95*288))


def main(archive,dest):
    assert __debug__
    a,repairs,control,status = rebuild(archive)
    dest.mkdir()
    np.save(dest/"bars.npy",a,allow_pickle=False)
    table(dest/"repairs.csv","open_ms original action",repairs)
    table(dest/"masked.csv.gz","open_ms reconstructed ohlc_equal btc_delta",control)
    raw = a.copy()
    for t,_,_ in repairs:
        raw[(t-START)//F] = np.nan
    counts = {"requests":status,"five_minute_grid":N,"bad_original":len(repairs),
              "actions":dict(Counter(row[2] for row in repairs)),
              "masked_valid":len(control),
              "masked_rebuilt":sum(x[1] for x in control),
              "masked_same_price":sum(x[2]==1 for x in control),
              "masked_max_abs_btc":max((abs(x[3]) for x in control if x[1]),default=None)}
    for name,arr in (("original",raw),("patched",a)):
        ok = feature_mask(arr)
        counts[name] = dict(all_hours=int(ok.sum()),test_hours=int(ok[-336*24:].sum()))
    counts.update(archive=sha(archive),bars=sha(dest/"bars.npy"))
    emit(dest/"quality.json",counts)
    print(counts)


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
