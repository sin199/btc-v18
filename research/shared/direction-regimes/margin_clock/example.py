"""Trace the earliest J per window from public inputs to the two marks. Python 3.12 standard library."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from hashlib import sha256
import io
import json
from math import exp, fsum, log1p
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile

from index_gap.recent import archive, cents, require, UM
from .offline import rows, HERE

STEP = 60000
STAT = "https://api-pub.bitfinex.com/v2/stats1/pos.size:1m:tBTCUSD:"


def day(t):
    return datetime.fromtimestamp(t//1000, timezone.utc).date().isoformat()


def margin(b, cache, evidence):
    ticks = range(b-60*STEP, b+1, STEP)
    series = {}
    for meta in rows(HERE/"sources/pages.csv"):
        left, stop = int(meta["start"]), int(meta["end"])
        if stop <= ticks[0] or left > b:
            continue
        name = meta["side"]
        url = f"{STAT}{name}/hist?start={left}&end={stop-1}&limit=10000&sort=1"
        require(name in ("long", "short") and meta["url"] == url, "margin source")
        if cache:
            raw = (cache/"bitfinex"/f"{name}-{left}.json").read_bytes()
        else:
            time.sleep(4.25)
            # A single attempt. If the server throttles, stop and respect its cooling interval.
            raw = subprocess.check_output(["curl", "-q", "--proto", "=https", "-fsS", "--max-time",
                                           "60", "--max-filesize", "4000000", url])
        require(sha256(raw).hexdigest() == meta["sha256"], "revised page "+url)
        evidence.append(dict(url=url, sha256=meta["sha256"], bytes=len(raw)))
        for t, x in json.loads(raw, parse_float=Decimal):
            if t in ticks:
                require((name, t) not in series and x >= 0, "statistics grid")
                series[name, t] = int((Decimal(x)*100000000).to_integral_value(rounding=ROUND_HALF_EVEN))
    require(len(series) == 122, "missing historic points")
    return {s: [series[s, t] for t in ticks] for s in ("long", "short")}


def candles(d, cache, evidence):
    wanted = range(d-61*STEP, d, STEP)
    bars = {}
    for r in rows(HERE.parent/"sources.csv"):
        month = r["month"]
        if r["tag"] != "perp" or month not in {day(wanted[0])[:7], day(wanted[-1])[:7]}:
            continue
        part = "BTCUSDT-1m-"+month
        url = UM+"monthly/klines/BTCUSDT/1m/"+part+".zip"
        raw = archive(r, url, cache/"months"/("perp-"+month+".zip") if cache else None)
        evidence.append(dict(url=url, sha256=r["sha256"], bytes=len(raw)))
        with ZipFile(io.BytesIO(raw)) as z, z.open(part+".csv") as f:
            for line in csv.reader(io.TextIOWrapper(f)):
                if not line[0].isdigit():
                    continue
                t = int(line[0])
                if t in wanted:
                    require(int(line[6]) == t+STEP-1 and int(line[8]) > 0 and t not in bars, "minute")
                    bars[t] = (cents(line[2]), cents(line[3]), cents(line[4]), Decimal(line[5]), Decimal(line[9]))
    return [bars[t] for t in wanted]


def recover(bars, data):
    close = bars[-1][2]
    base = [10000*(close-bars[-h-1][2])/bars[-h-1][2] for h in (1, 5, 15, 60)]
    for h in (5, 15):
        amount = sum(x[3] for x in bars[-h:])
        base.append(float((2*sum(x[4] for x in bars[-h:])-amount)/amount))
    for h in (11, 60):
        top, bottom = max(r[0] for r in bars[-h:]), min(r[1] for r in bars[-h:])
        if h == 11:
            require(top*500 <= bottom*501, "quiet")
        base.append((close-bottom)/(top-bottom) if top != bottom else .5)
    base.append(10000*(top-bottom)/bottom)
    def change(side, k):
        return data[side][-1]-data[side][-1-k]
    def net(k):
        return change("long", k)-change("short", k)
    def g(y):
        return ((y > 0)-(y < 0))*log1p(abs(y)/100000000)
    extra = [g(change("long", 15)), g(change("short", 15)), g(net(5)), g(net(60)),
             g(net(15)), abs(g(net(15)))*base[2]]
    return net(15), {"B": base, "X": base+extra}


def evaluate(features, weights):
    x = [1.]+[max(-4., min(4., (v-mu)/sd)) for v, mu, sd in
              zip(features, weights["mean"], weights["scale"], strict=True)]
    def side(which):
        log_odds = fsum(a*b for a, b in zip(x, weights[which], strict=True))
        return 1/(1+exp(-log_odds))
    return round((side("up")-side("down"))*1e8)


def reference(d, evidence, cache):
    wanted = [d+n*STEP for n in (2, 5, 32, 35)]
    out = {}
    for r in rows(HERE.parent/"index_gap/rank-lock/days.csv"):
        date = r["date"]
        if date not in {day(t) for t in wanted}:
            continue
        part = "BTCUSDT-trades-"+date
        url = UM+"daily/trades/BTCUSDT/"+part+".zip"
        raw = archive(r, url, cache/"daily"/(part+".zip") if cache else None)
        evidence.append(dict(url=url, sha256=r["sha256"], bytes=len(raw)))
        targets = {t for t in wanted if day(t) == date}
        with ZipFile(io.BytesIO(raw)) as z, z.open(part+".csv") as f:
            for line in f:
                if not line[:1].isdigit():
                    continue
                fields = line.split(b",")
                t = int(fields[4])
                clock = t-t % STEP
                if clock in targets:
                    require(t < clock+10000, "no quote in allowed span")
                    out[clock] = dict(id=int(fields[0]), first_ms=t, cents=cents(fields[1].decode()))
                    targets.remove(clock)
                    if not targets:
                        break
        require(not targets, "missing minute")
    require(len(out) == 4, "four marks")
    return out


def rebuild(window, cache):
    sample = min((x for x in rows(HERE/"locked/calls.csv") if x["window"] == window
                  and x["age"] == "5" and x["arm"] == "J"), key=lambda x: int(x["d"]))
    d, b, block = (int(sample[k]) for k in ("d", "b", "block"))
    require(b == d-5*STEP and d % (5*STEP) == 0 and block <= d, "timing")
    evidence = []
    data = margin(b, cache, evidence)
    net, factors = recover(candles(d, cache, evidence), data)
    require(net == int(sample["net15"]) and net != 0, "net change")
    warm = (r for r in rows(HERE/"calendar/warmup.csv.gz") if r["age"] == "5")
    hist = [abs(int(r["net15"])) for r in warm if int(r["d"]) >= d-120*1440*STEP]
    record = None
    for r in rows(HERE/"calendar/screen-5.csv.gz"):
        at = int(r["d"])
        if at == d:
            record = r
            break
        if at >= d-120*1440*STEP and int(r["reason"]) >= 4:
            hist.append(abs(int(r["net15"])))
    ge = sum(x >= abs(net) for x in hist)
    require(record and record["reason"] == "9" and len(hist) == int(record["n"]) >= 4096
            and ge == int(record["ge"]) < 180, "rank not justified")
    fit = next(f for f in json.loads((HERE/"locked/models.json").read_text())["fits"]
               if f["block"] == block and f["age"] == 5)
    scores = {k: evaluate(x, fit[k]) for k, x in factors.items()}
    for k, v in scores.items():
        require(abs(v-int(sample["score_"+k])) <= 1 and (v > 0)-(v < 0) == int(sample[k]), "prediction")
    marks = reference(d, evidence, cache)
    proof = {int(r["planned"]): r for r in rows(HERE/"raw/prices.csv")
             if r["arm"] == "J" and int(r["d"]) == d}
    results = {}
    for wait in (2, 5):
        start = d+wait*STEP
        stop = start+30*STEP
        for clock in [start, stop]:
            for key, value in marks[clock].items():
                require(int(proof[clock][key]) == value, "trade verification")
        delta = marks[stop]["cents"]-marks[start]["cents"]
        results[str(wait)] = dict(entry=marks[start], end=marks[stop], actual=(delta > 0)-(delta < 0),
                                  correct_X=delta*int(sample["X"]) > 0)
    return dict(window=window, first_J_UTC=datetime.fromtimestamp(d//1000, timezone.utc).isoformat(),
                d=d, b=b, block=block, net15_e8=net, eligible=len(hist), ge=ge, scores=scores,
                positions_e8={k: [x[-16], x[-1]] for k, x in data.items()}, marks=results,
                public_sources=evidence)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("window", choices=("primary", "recent"))
    sources = p.add_mutually_exclusive_group(required=True)
    sources.add_argument("--cache", type=Path)
    sources.add_argument("--public", action="store_true")
    opts = p.parse_args()
    print(json.dumps(rebuild(opts.window, opts.cache), sort_keys=True, indent=2))
