"""Independent B14 paired evaluation with integer thresholds and Decimal cash flows."""
from argparse import ArgumentParser
from collections import defaultdict, namedtuple
import csv
from decimal import Decimal as D
import gzip
from pathlib import Path

import numpy as np

MIN, STEP, SLOT = 60_000, 300_000, 28_800_000
Bar = namedtuple("Bar", "open high low close")
Tape = namedtuple("Tape", "bars closes rates")


def cents(px):
    c = D(str(px)) * 100
    assert c == int(c) and c > 0
    return int(c)


def load(box, venue):
    src = box.parents[3]
    fn, width = ("binance.bin", 10) if venue == "bn" else ("okx.bin", 9)
    n = 90 * 288 + 27
    raw = np.fromfile(src/fn, "<f8").reshape(-1, width)[-n:]
    bars = {int(b[0])+STEP: Bar(*map(cents, b[1:5])) for b in raw}
    mark = {int(b[0])+STEP: D(str(b[-1])) for b in raw}
    with np.load(src/("minute.npz" if venue == "bn" else "okx-minute.npz")) as f:
        mins = f["c"][-n:] if venue == "bn" else f["a"][-n:, :, 6]
    assert mins.shape == (n, 5)
    first = min(bars)-4*MIN
    closes = {first+i*MIN: cents(p) for i, p in enumerate(mins.ravel())}
    extra = box/"b14"/"extend"/"inputs"
    for path in (box.parents[1]/"d8"/"flow"/"inputs"/f"{venue}.csv.gz",
                 extra/f"{venue}-5m.csv.gz"):
        with gzip.open(path, "rt") as f:
            for r in csv.DictReader(f):
                t = int(r["t"])
                assert t not in bars
                bars[t] = Bar(*(cents(r[k]) for k in Bar._fields))
    for folder in (box.parent/"inputs",box/"inputs",extra):
        chunk = []
        with gzip.open(folder/f"{venue}-1m.csv.gz","rt") as f:
            for r in csv.DictReader(f):
                t = int(r["t"])
                assert t not in closes
                minute = Bar(*(cents(r[k]) for k in Bar._fields))
                chunk.append(minute)
                closes[t] = minute.close
                if t % STEP == 0:
                    assert len(chunk)==5
                    b = Bar(chunk[0].open,max(m.high for m in chunk),min(m.low for m in chunk),minute.close)
                    if folder == box/"inputs":
                        assert t not in bars
                        bars[t] = b
                    else:
                        assert b == bars[t]
                    chunk.clear()
        assert not chunk
    assert max(closes)-min(closes) == MIN*(len(closes)-1)
    assert max(bars)-min(bars) == STEP*(len(bars)-1)
    for t,b in bars.items():
        assert t % STEP == 0 and b.close == closes[t] and b.low <= b.open <= b.high
        assert all(b.low <= closes[t-j*MIN] <= b.high for j in range(5))
    rates = {}
    for fn in [src/"codex-b"/"data"/f"{venue}-funding.csv",
               src/"codex-b"/"versions"/"last-funding.csv",
               box.parent/"inputs"/f"{venue}-funding.csv",
               box/"inputs"/f"{venue}-funding.csv",
               extra/f"{venue}-funding.csv"]:
        with fn.open() as f:
            for r in csv.DictReader(f):
                if r.get("venue",venue) != venue:
                    continue
                ts = int(r.get("ts_ms",r.get("t")))
                at = (ts + SLOT//2)//SLOT*SLOT
                if at < first or at > max(closes):
                    continue
                assert at not in rates and abs(ts-at) <= 1000
                px = D(r["mark"]) if r["mark"] else mark[at]
                rates[at] = D(r["rate"]) * px
    assert set(rates) == set(range(((first+SLOT-1)//SLOT)*SLOT,max(closes)+1,SLOT))
    return Tape(bars, closes, rates)


def breach(b, lo, hi):
    if b.high > hi and b.low < lo:
        return 2
    return int(b.high > hi) - int(b.low < lo)


def check_setup(tape,t,lo,hi):
    assert t % (3*STEP) == 0
    previous = [tape.bars[t-j*STEP] for j in range(3,27)]
    assert min(b.low for b in previous) == lo and max(b.high for b in previous) == hi
    assert 4*(lo+hi) <= 2000*(hi-lo) <= 25*(lo+hi)
    assert all(not breach(tape.bars[t-i*STEP],lo,hi) for i in range(3))
    assert hi-lo <= 10*(tape.bars[t].close-lo) <= 9*(hi-lo)
    p = [tape.bars[t-i*STEP].close for i in range(25)]
    assert 5*abs(p[-1]-p[0]) <= 2*sum(abs(a-b) for a,b in zip(p,p[1:]))


def net(entry, exit_px, side, charge, slip, fee):
    bought = entry*(1+D(side*slip)/10000)
    sold = exit_px*(1-D(side*slip)/10000)
    commission = (bought+sold)*fee/10000
    return ((sold-bought)*side-commission)/entry*10000-charge


def simulate(tape,t,delay,s,l,h):
    entry_at = t+delay*MIN
    first_bar = tape.bars[t+STEP]
    expired = (breach(first_bar,l,h) != 0 if delay == 5 else
               any(not l <= tape.closes[t+k*MIN] <= h for k in (1,2)))
    if expired:
        return dict(state="expired",strict=0,correct30=0),dict.fromkeys(
            ["entry","closed","exit","charge","net","stress"],"")
    p = tape.closes[entry_at]
    correct30 = int(s*(tape.closes[entry_at+30*MIN]-p)>0)
    entry = D(p)/100
    stop = entry*(1-D(s)/200)
    take = entry*(1+D(s)/100)
    first_time = direction = None
    state = "timeout"
    # The +2 sensitivity may only stop on the partial bar, never take profit.
    for k in range(2 if delay==5 else 1,38):
        end = t+k*STEP
        b = tape.bars[end]
        if first_time is None and breach(b,l,h):
            first_time = end
            direction = breach(b,l,h)
        loss, gain = (p-b.low,b.high-p) if s==1 else (b.high-p,p-b.low)
        if 200*loss >= p:
            state = "stop"
            px = D(b.open)/100
            exit_px = px if k>1 and (px-stop)*s<0 else stop
            break
        if k>1 and 100*gain >= p:
            state,exit_px = "target",take
            break
    else:
        exit_px = D(b.close)/100
    strict = int(state=="target" and direction==s and
                 entry_at+10*MIN<=first_time<=entry_at+120*MIN)
    due = (entry_at//SLOT+1)*SLOT
    charge = tape.rates[due]*s*10000/entry if due<=end else D(0)
    cash = dict(entry=entry,closed=end,exit=exit_px,charge=charge,
                net=net(entry,exit_px,s,charge,2,5),stress=net(entry,exit_px,s,charge,5,10))
    return dict(state=state,strict=strict,correct30=correct30),cash


def check(box, source):
    markets = {v:load(box,v) for v in ("bn","okx")}
    clocks = defaultdict(list)
    with source.open() as f:
        for row in csv.DictReader(f):
            period,v,m = (row[k] for k in ("period","venue","method"))
            t,s,lo,hi = int(row["t"]),int(row["side"]),cents(row["lo"]),cents(row["hi"])
            assert s in (-1,1) and period in ("recent","90d","new")
            clocks[period,v,m].append(t)
            check_setup(markets[v],t,lo,hi)
            for d in (5,2):
                key = dict(period=period,venue=v,method=m,t=t,delay=d)
                result,cash = simulate(markets[v],t,d,s,lo,hi)
                yield dict(key,**result),dict(key,**cash)
    for times in clocks.values():
        times.sort()
        assert all(b-a>=39*STEP for a,b in zip(times,times[1:]))


def save(rows,output):
    with output.open("w",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    p = ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--box",type=Path,default=Path(__file__).resolve().parents[2])
    args = p.parse_args()
    result,cash = zip(*check(args.box.resolve(),args.source))
    args.out.mkdir(exist_ok=True,parents=True)
    save(result,args.out/"audit.csv")
    save(cash,args.out/"cash.csv")
