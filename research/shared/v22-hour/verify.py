"""Independent replay of both input gates and settlement. No imports from the scorer."""
from collections import Counter
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from math import isclose, log, pi, sqrt
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import numpy as np

from collect import DAY, F, H, M, WINDOWS

REF = "dbee5e9ba2a0050380d462f1112f482f7b00f5ca"
PIN = "dea4bff5f077345bbb1953bd8afa71a67f13e1fb9648d1a9f96f934bb98a6ec5"


def table(file):
    op = gzip.open if file.suffix==".gz" else open
    with op(file,"rt") as handle:
        yield from csv.DictReader(handle)


def eq(a,b):
    if a == "" or b is None:
        assert a == "" and b is None, (a,b)
    else:
        assert isclose(float(a),float(b),rel_tol=1e-11,abs_tol=1e-9), (a,b)


def parse(file,w):
    times = set()
    bars = {k:{} for k in ("m","s","h","index","mark")}
    with gzip.open(file) as handle:
        for line in handle:
            packet = json.loads(line)
            url = urlsplit(packet["url"])
            q = parse_qs(url.query)
            limit = int(q["after"][0])
            if not w.begin < limit <= w.end or packet["exit"] or packet["status"]!=200:
                continue
            assert url.hostname=="www.okx.com" and url.scheme=="https"
            body = packet["body"]
            assert sha256(body.encode()).hexdigest()==packet["sha256"]
            parts = json.loads(body)
            assert parts["code"]=="0"
            k = ("index" if "index-" in url.path else "mark" if "mark-" in url.path
                 else {"1m":"m","5m":"s","1H":"h"}[q["bar"][0]])
            assert q["instId"] == ["BTC-USDT" if k=="index" else "BTC-USDT-SWAP"]
            for row in parts["data"]:
                t = int(row[0])
                assert w.begin<=t<limit and t%dict(m=M,h=H).get(k,F)==0
                if (k,t) in times:
                    bars[k].pop(t,None)
                    continue
                times.add((k,t))
                o,h,l,c = map(float,row[1:5])
                if row[-1]!="1" or not 0<l<=min(o,c)<=max(o,c)<=h:
                    continue
                v = list(map(float,row[5:8])) if k in ("m","s","h") else []
                if v and not min(v)>0 and any(v):
                    v = [-1.,-1.,-1.]
                bars[k][t] = (o,h,l,c,*v)
    return bars


def aggregate(lst):
    if not lst or not all(lst):
        return None
    return (lst[0][0],max(z[1] for z in lst),min(z[2] for z in lst),lst[-1][3])


def inputs(archive,w):
    data = parse(archive,w)
    minute, swaps, native = data["m"], data["s"], data["h"]
    labels = {t:x for t,x in minute.items() if x[4]>0}
    valid = {}
    for t in range(w.begin,w.end,F):
        chunk = [minute.get(t+k*M) for k in range(5)]
        if t not in swaps or aggregate(chunk) != swaps[t][:4]:
            for k in range(5):
                labels.pop(t+k*M,None)
        elif swaps[t][4]>0:
            valid[t] = swaps[t]
    flags = {"R":set(),"H":set(),"hide":set()}
    for t in range(w.begin,w.end,H):
        r = aggregate([valid.get(t+F*j) for j in range(12)])
        if r:
            flags["R"].add(t)
        x = native.get(t)
        if not x or x[4]<=0 or not x[2]-1e-6<=x[6]/x[5]<=x[1]+1e-6:
            continue
        chunk = [minute.get(t+k*M) for k in range(60)]
        fallback = None
        if all(v and v[4]>=0 for v in chunk):
            fallback = aggregate([v for v in chunk if v[4]>0])
        if fallback==x[:4]:
            flags["hide"].add(t)
        if (r or fallback)==x[:4]:
            flags["H"].add(t)
    return valid,labels,flags,data["index"],data["mark"]


def old_decisions(w,history,valid,idx,mark):
    # Replay the exact prior research implementation, isolated at its git hash.
    code = subprocess.check_output(
        ["git","show",REF+":research/shared/v22-rebound/calls.cjs"],
        cwd=Path(__file__).resolve().parent)
    assert sha256(code).hexdigest()==PIN
    rows = []
    for t in range(w.begin,w.stop-F,F):
        x = valid.get(t)
        rows.append([t,*(list(x[:4])+list(x[5:7]) if x else [None]*6),
                     idx[t][3] if t in idx else None,mark[t][3] if t in mark else None])
    return json.loads(subprocess.check_output(["node","-e",code.decode(),"prior",str(history.resolve())],
                      input=json.dumps([(w.start-w.begin)//F-1,rows]).encode()))


def check_inputs(w,archive,history,frozen):
    valid,labels,flags,idx,mark = inputs(archive,w)
    past = old_decisions(w,history,valid,idx,mark)
    times = range(w.start,w.stop,F)
    clocks = list(table(frozen/"clock.csv.gz"))
    for row in table(frozen/"hour.csv"):
        t = int(row["open_ms"])
        for k in ("R","H"):
            eq(row[k], t in flags[k])
    # Build each raw decision's eligibility separately before applying cooldown.
    history_ok = {"R":set(),"H":set()}
    for end in range(w.start-H,w.stop,H):
        for k in history_ok:
            if all(end-H*d in flags[k] for d in range(1,151)):
                history_ok[k].add(end)
    eligible = {"R":set(),"H":set()}
    for t in range(w.start-6*F,w.stop,F):
        if not (all(t-d*F in valid for d in range(1,146)) and
                all(t-F-d*DAY in valid for d in range(1,21)) and
                all(t-d*F in idx and t-d*F in mark for d in range(1,74))):
            continue
        for k in eligible:
            if t-t%H in history_ok[k]:
                eligible[k].add(t)
    tally = Counter()
    signals = {}
    for t,row,control in zip(times,clocks,past,strict=True):
        assert int(row["T"])==t
        eq(row["R"],control)
        for k in ("R","H"):
            good = all(t-j*F in eligible[k] for j in range(7))
            assert bool(row[k])==good, (t,k)
            tally[k]+=int(good)
        if row["R"] and row["H"]:
            tally["common"]+=1
            assert row["H"]==row["R"] and row["conflict_rejected"]=="1"
            restored = t-t%H-84*H in flags["hide"]
            eq(row["masked_restored"],restored)
            tally["masked_restored"]+=int(restored)
        if row["H"]:
            c = [valid[t-j*F][3] for j in range(1,147)]
            v = .06*sum((10000*log(a/b))**2*.94**j
                        for j,(a,b) in enumerate(zip(c[:144],c[1:])))
            sigma = max(1,sqrt(6*v))
            eq(row["sigma"],sigma)
            if int(row["H"]):
                keep = 2*sigma*sigma >= 196*pi
                eq(row["keep"],keep)
                signals[t] = (int(row["H"]),int(keep),int(not row["R"]))
    report = json.loads((frozen/"quality.json").read_text())["counts"]
    assert all(report[key]==tally[key] for key in ("common","R","H","masked_restored"))
    assert len(signals)==report["H_calls"]
    return labels,signals


def settle(t,signal,prices):
    s,keep,gain = signal
    entry = prices.get(t+M)
    p = entry[0] if entry else None
    q = [prices[t+m*M][3] if t+m*M in prices else None for m in (30,45,60)]
    hit = [int((end-p)*s>0) if p and end else None for end in q]
    cost = [None]*4
    if p and q[0]:
        a,b = Decimal(str(p)),Decimal(str(q[0]))
        raw = (b-a)*s*10000
        cost = [int(abs(raw)>=14*a),float(raw/a),
                float((raw-7*(a+b))/a),float((raw-15*(a+b))/a)]
    return (t,s,keep,gain,p,*q,*hit,*cost)


def check_settlement(w,labels,signals,out):
    raw = [settle(t,s,labels) for t,s in signals.items()]
    for r,z in zip(table(out/"calls.csv"),raw,strict=True):
        for a,b in zip(r.values(),z,strict=True):
            eq(a,b)
    sets = {"all":lambda z:True,"keep":lambda z:z[2],"reject":lambda z:not z[2],
            "common":lambda z:not z[3],"gained":lambda z:z[3],"gain_keep":lambda z:z[3] and z[2],
            "long":lambda z:z[1]>0,"short":lambda z:z[1]<0}
    for r in table(out/"summary.csv"):
        block = [z for z in raw if sets[r["group"]](z)]
        eq(r["issued"],len(block))
        for i,m in enumerate((30,45,60)):
            hit = [z[8+i] for z in block if z[8+i] is not None]
            eq(r[f"n{m}"],len(hit))
            eq(r[f"right{m}"],sum(hit))
            eq(r[f"acc{m}"],sum(hit)/len(hit) if hit else None)
        for col,key in enumerate(("abs14_rate","gross_bp","net_bp","stress_bp"),11):
            xs = [z[col] for z in block if z[col] is not None]
            eq(r[key],sum(xs)/len(xs) if xs else None)

    # Resample daily totals using expanded day indices instead of replication weights.
    rng = np.random.default_rng(22071 if w.name=="E" else 22072)
    starts = rng.integers(w.days,size=(10000,(w.days+6)//7))
    ix = (np.repeat(starts,7,axis=1)[:,:w.days]+np.arange(w.days)%7)%w.days
    ix = np.vstack((np.arange(w.days),ix))
    parts = []
    for kept in (1,0):
        daily = np.zeros((4,w.days))
        for z in raw:
            if z[2]==kept and z[8] is not None:
                daily[:,(z[0]-w.start)//DAY] += [1,z[11],z[8],z[13]]
        parts.append(np.stack([v[ix].sum(1) for v in daily]))
    (k,a,d,y),(r,b,e,z) = parts
    with np.errstate(invalid="ignore",divide="ignore"):
        replays = (a/k-b/r,d/k-e/r,-z/(k+r))
    for j,(record,vals) in enumerate(zip(table(out/"tests.csv"),replays,strict=True)):
        eq(record["estimate"],vals[0] if np.isfinite(vals[0]) else None)
        good = vals[1:][np.isfinite(vals[1:])]
        eq(record["valid"],len(good))
        if len(good):
            lo,hi = np.percentile(good,[100/240,23900/240])
            eq(record["low"],lo)
            eq(record["high"],hi)
        enough = min(k[0],r[0])>=50 and k[0]+r[0]>=.99*len(raw) and len(good)>=9900
        status = ("INSUFFICIENT" if not enough else "PASS"
                  if lo>0 and (j!=2 or y[0]>0) else "FAIL")
        assert record["verdict"]==status


def main(archive,history,frozen,results):
    assert __debug__
    for w in WINDOWS:
        labels,signals = check_inputs(w,archive,history,frozen/w.name)
        check_settlement(w,labels,signals,results/w.name)
        print(w.name, "verified", w.days*288, "clocks,",len(signals),"calls, 3 comparisons")


if __name__ == "__main__":
    main(*map(Path,sys.argv[1:]))
