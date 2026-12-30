"""Second reader for every contract, independent of the study parser and its phase logic."""
from collections import deque
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from math import isqrt
from pathlib import Path
from zipfile import ZipFile
from calendar import monthrange
import csv
import json
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
M, S, E = 60000, 1638316800000, 1796083200000
COLD = -10**12
BASE = "https://data.binance.vision/data/futures/"


def require(ok, name):
    if not ok:
        raise RuntimeError(name)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def write(path, report):
    with path.open("x") as f:
        json.dump(report, f, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


def period(ym):
    year, month = divmod(ym, 12)
    return datetime(year, month+1, 1, tzinfo=timezone.utc)


def stamp(x):
    return int(x.timestamp())*1000


def integer(b, scale):
    a = Decimal(b.decode())*scale
    require(int(a) == a, b)
    return int(a)


def raw(cache, j, venue, identifier, rows):
    end, begin = stamp(period(j+1)), stamp(period(j))
    n = (end-begin)//M
    month = period(j).strftime("%Y-%m")
    name = identifier+"-1m-"+month
    f = name+".zip"
    url = BASE+venue+"/monthly/klines/"+identifier+"/1m/"+f
    record = rows.pop(url)
    require(record["venue"] == venue and record["month"] == month and record["symbol"] == identifier
            and int(record["expected"]) == n, name)
    qty = np.full(n, -(2**63), dtype="<i8")
    present = np.zeros(n, dtype=bool)
    if record["status"] == "OK":
        archive = cache/f
        digest, label = (cache/(f+".CHECKSUM")).read_text().split()
        require(label.lstrip("*") == f and archive.stat().st_size == int(record["bytes"]) and
                digest == record["sha256"] == sha256(archive.read_bytes()).hexdigest(), name)
        multiplier = 1 if venue == "cm" else 1000
        with ZipFile(archive) as z:
            require(z.namelist() == [name+".csv"], "unexpected archive layout")
            with z.open(name+".csv") as src:
                total = bought = zero = 0
                last = -1
                for pos, line in enumerate(src):
                    if pos == 0 and line.startswith(b"open_time,"):
                        continue
                    fields = line.rstrip().split(b",")
                    t = int(fields[0])
                    i, r = divmod(t-begin, M)
                    require(len(fields) == 12 and r == 0 and last < i < n and int(fields[6]) == t+M-1,
                            (name, pos))
                    v, b = integer(fields[5], multiplier), integer(fields[9], multiplier)
                    require(0 <= b <= v and (int(fields[8]) == 0) == (v == 0), (name, pos))
                    qty[i], present[i] = b-(v-b), True
                    zero += int(v == 0)
                    total += v
                    bought += b
                    last = i
        idx = np.flatnonzero(present)
        require((total, bought, zero, len(idx), begin+idx[0]*M, begin+idx[-1]*M) ==
                tuple(int(record[k]) for k in ("total", "buy", "zero", "rows", "first_ms", "last_ms")), name)
    else:
        require(record["status"] == "HTTP404" and not record["sha256"] and int(record["rows"]) == 0,
                "missing slot")
    require(sha256(qty.tobytes()).hexdigest() == record["flow_sha256"]
            and n-present.sum() == int(record["missing"]), ("native checks", name))
    return [int(q) if known else None for q, known in zip(qty, present, strict=True)]


def fixed(value, square):
    if not square:
        return COLD
    x = value**2 * 10000**2 * 672
    z = isqrt(x//square)
    compare = 4*x - square*(2*z+1)**2
    amount = z+int(compare > 0 or (not compare and z % 2 == 1))
    return -amount if value < 0 else amount


def history(minutes):
    # Each update consumes one closed five-minute group. The two prior groups and this
    # group form one 15-minute bin. A queue per phase ends before the current bin.
    prior = [deque() for _ in range(3)]
    squares = [0, 0, 0]
    live = [0, 0, 0]
    bins = deque(maxlen=3)
    ans = [COLD]
    for offset in range(0, len(minutes), 5):
        sub = minutes[offset:offset+5]
        bins.append(None if None in sub else sum(sub))
        if len(bins) < 3:
            ans.append(COLD)
            continue
        k = offset//5 % 3
        series = prior[k]
        current = None if None in bins else sum(bins)
        ans.append(fixed(current, squares[k]) if current is not None and live[k] == 672 else COLD)
        series.append(current)
        if current is not None:
            live[k] += 1
            squares[k] += current**2
        if len(series) > 672:
            q = series.popleft()
            if q is not None:
                live[k] -= 1
                squares[k] -= q**2
    return ans


def run(cache, bars, flow, target):
    rows = read(HERE/"inputs/quarters.csv")
    refs = {r["url"]: r for r in rows}
    require(len(refs) == len(rows) == 160, "quarter calendar")
    a = np.load(flow/"grid.npy", mmap_mode="r", allow_pickle=False)
    require(a.shape == ((E-S)//(M*5), 8) and sha256(a.tobytes()).hexdigest() ==
            json.loads((HERE/"inputs/grid.json").read_text())["sha256"], "version")
    p = np.load(bars/"perp.npy", mmap_mode="r", allow_pickle=False)
    path = (p[:, 5]-(p[:, 4]-p[:, 5])).tolist()
    require(np.array_equal(history(path)[:-1], a[:, 1]), "perpetual exact RMS")
    for j in range(2021*12+11, 2026*12+11, 3):
        expiry = period(j+3)
        for day in range(monthrange(expiry.year, expiry.month)[1], 20, -1):
            friday = expiry.replace(day=day)
            if friday.weekday() == 4:
                break
        for venue, ticker, col in [("um", "BTCUSDT_", 2), ("cm", "BTCUSD_", 3)]:
            symbol = ticker+friday.strftime("%y%m%d")
            chunks = [raw(cache, i, venue, symbol, refs) for i in range(j-1, j+3)]
            stream = history(sum(chunks, []))[len(chunks[0])//5:-1]
            start, stop = [(stamp(period(i))-S)//(M*5) for i in (j, j+3)]
            require(np.array_equal(stream, a[start:stop, col]), symbol)
        print(period(j).strftime("%Y-%m"), "checked", flush=True)
    require(not refs, "unused contracts")
    g = p[:, 1:3]
    for j, row in enumerate(a.tolist()):
        h, perp, u, c, signal, ready, narrow, keep = row
        q = COLD if COLD in (u, c) else min((u, c), key=abs) if u*c > 0 else 0
        bar = int(h >= 61 and np.all(p[h-61:h, 4] > 0))
        quiet = int(h >= 61 and 500*g[h-11:h, 0].max() <= 501*g[h-11:h, 1].min())
        good = int(COLD not in (perp, u, c) and bar and quiet)
        require((j*5, q, bar, quiet, good) == (h, signal, ready, narrow, keep), ("row", j))
    write(target, dict(rolls=20, groups=40, archives=sum(r["status"] == "OK" for r in rows),
                       unavailable=sum(r["status"] != "OK" for r in rows),
                       raw_contract_minutes=sum(int(r["rows"]) for r in rows),
                       flow_points=3*len(a), five_minute_rows=len(a), errors=0))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
