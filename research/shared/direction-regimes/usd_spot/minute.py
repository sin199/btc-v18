"""Alternate-granularity audit of all primary and extra-five-minute dollar inputs, no labels."""
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

from .feed import get

ROOT = Path(__file__).resolve().parent.parent


def ensure(ok, name):
    if not ok:
        raise ValueError(name)


def cases():
    # cover h-5-60-30-5 through h, merging overlapping public intervals
    with (ROOT/"receipt_path/lock/calls.csv").open() as f:
        d = [int(r["d"])//1000 for r in csv.DictReader(f)]
    ensure(d == sorted(set(d)) and len(d) == 1084, "roster")
    return [(t, (t-60)//300*300) for t in d]


def chunks():
    spans = []
    for _, h in cases():
        a = h-6000
        if spans and spans[-1][1] >= a and h-spans[-1][0] <= 60000:
            spans[-1][1] = h
        else:
            spans.append([a, h])
    for a, b in spans:
        for sym in ("btc", "usdt"):
            yield sym, a, b


def request(page):
    sym, a, b = page
    ensure(sym in ("btc", "usdt") and 1653868800 <= a < b <= 1796083200 and
           a % 60 == b % 60 == 0 and (b-a)//60 <= 1000, "range")
    return (f"https://www.bitstamp.net/api/v2/ohlc/{sym}usd/?step=60&limit={(b-a)//60}"
            f"&start={a}&end={b-1}")


def name(page):
    return "-".join(map(str, page))+".json.gz"


def parse(page, raw):
    sym, a, b = page
    content = json.loads(raw)["data"]
    ensure(content["pair"] == sym.upper()+"/USD", "pair")
    points = {}
    for rec in content["ohlc"]:
        t = int(rec["timestamp"])
        close = Decimal(rec["close"])*10**8
        vol = Decimal(rec["volume"])
        ensure(t not in points and a <= t < b and t % 60 == 0, "timestamps")
        ensure(close > 0 and int(close) == close and vol >= 0, "units")
        points[t] = int(close) if vol > 0 else 0
    ensure(bool(points), ("empty", page))
    return points


def fetch(cache):
    cache.mkdir(parents=True, exist_ok=True)

    def one(page):
        f = cache/name(page)
        if f.is_file():
            parse(page, gzip.decompress(f.read_bytes()))
            return 0
        raw = get(request(page))
        parse(page, raw)
        with f.open("xb") as stream:
            stream.write(gzip.compress(raw, mtime=0))
        return 1

    todo = list(chunks())
    with ThreadPoolExecutor(max_workers=2) as pool:
        it = [pool.submit(one, page) for page in todo]
        count = 0
        try:
            for j, work in enumerate(it, 1):
                count += work.result()
                if j % 100 == 0 or j == len(it):
                    print(j, len(it), "pages verified,", count, "downloaded", flush=True)
        finally:
            for work in it:
                work.cancel()


def write(dest, rows):
    with dest.open("x") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def resolve(values, end, span):
    # Age interval [age, age+1] minutes from the edge, where age is counted from the bar end.
    for second in range(end-60, end-span*60-1, -60):
        if values.get(second, 0) > 0:
            return values[second], (end-second)//60-1
    return 0, -1


def audit(cache, lock, dest):
    book = {"btc": {}, "usdt": {}}
    report = []
    for page in chunks():
        sym, start, end = page
        raw = gzip.decompress((cache/name(page)).read_bytes())
        lookup = parse(page, raw)
        for t, c in lookup.items():
            ensure(book[sym].setdefault(t, c) == c, "consistent overlapping bars")
        report.append(dict(pair=sym, start=start, end=end, rows=len(lookup), bytes=len(raw),
                           digest=sha256(raw).hexdigest(), url=request(page)))
    with gzip.open(lock/"quotes.csv.gz", "rt") as f:
        grid = {(int(row["d"]), int(row["lag"]), int(row["ago"])): row
                for row in csv.DictReader(f)}
    ensure(len(grid) == 1084*9, "test evidence")
    rows = []
    for d, h in cases():
        for lag in (0, 5):
            for ago in (0, 15, 60):
                e = h-(lag+ago)*60
                row = grid[d*1000, lag, ago]
                ensure(int(row["edge"]) == 1000*e, "asof time")
                btc, btc_age = resolve(book["btc"], e, 5)
                fx, fx_age = resolve(book["usdt"], e, 35)
                expected = int(row["btc"]) if int(row["btc_ok"]) else 0
                complete = all(k in book["btc"] for k in range(e-300, e, 60)) and all(
                    k in book["usdt"] for k in range(e-2100, e, 60))
                rows.append(dict(d=d*1000, lag=lag, ago=ago, use=int(row["use"]), complete=int(complete),
                                 btc_age=btc_age, fx_age=fx_age, btc=btc, fx=fx,
                                 btc_match=int(btc == expected),
                                 fx_match=int(fx == int(row["fx"]) and
                                              (fx_age//5*5 if fx_age >= 0 else -1) == int(row["fx_age"]))))
    summary = dict(pages=len(report), bytes=sum(r["bytes"] for r in report),
                   minutes={s: len(x) for s, x in book.items()}, edges=len(rows),
                   incomplete=sum(not r["complete"] for r in rows),
                   btc_errors=sum(not r["btc_match"] for r in rows),
                   fx_errors=sum(not r["fx_match"] for r in rows),
                   usable_errors=sum(r["use"] and not (r["complete"] and r["btc_match"] and r["fx_match"])
                                     for r in rows))
    dest.mkdir()
    write(dest/"pages.csv", report)
    write(dest/"ages.csv", rows)
    with (dest/"checks.json").open("x") as f:
        print(json.dumps(summary, indent=2, sort_keys=True), file=f)
    print(summary)


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch(Path(sys.argv[2]))
    elif sys.argv[1] == "audit":
        audit(*map(Path, sys.argv[2:]))
    else:
        raise SystemExit("fetch CACHE or audit CACHE LOCK NEW_OUTPUT")
