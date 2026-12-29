"""Collect fixed V23 one-minute windows from public BTC perpetual endpoints.

Each T is a five-minute close. Fetch [T,T+60m) and export minute closes T+1
through T+60 inclusive. --verify rebuilds from the archived responses offline.
No labels, prices or outcomes from the call ledger determine the windows.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import hashlib
import math
from pathlib import Path
import sys

JOINT = Path(__file__).resolve().parents[1] / "joint-target"
sys.path.insert(0, str(JOINT))
from fetch import BN, OK, PAIR, STEP, collect, ohlc, require, table, unpack

M = 60_000
CLOCK = "33a6af9cdb6d2ff8f5159d325714f5f2828fa08de446b7150a7ce6b604480a6b"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def requests():
    with (JOINT/"results/calls.csv").open(newline="") as f:
        keys = sorted((r["venue"], int(r["t"])) for r in csv.DictReader(f)
                      if r["period"] == "fresh" and r["model"] == "V23")
    digest = sha("".join(f"{v},{t}\n" for v, t in keys).encode())
    require(digest == CLOCK and len(set(keys)) == 61, "Frozen V23 schedule mismatch")
    for venue, t in keys:
        end = t+60*M
        if venue == "bn":
            url = BN+f"klines?symbol=BTCUSDT&interval=1m&startTime={t}&endTime={end-1}&limit=60"
        else:
            url = OK+f"market/history-candles?instId={PAIR}&bar=1m&after={end}&limit=60"
        yield (venue,t), url


def window(venue, t, rows):
    rows = sorted(rows, key=lambda r: int(r[0]))
    require([int(r[0]) for r in rows] == list(range(t, t+60*M, M)),
            f"Incomplete or duplicated minute window: {venue} {t}")
    for row in rows:
        close = int(row[0])+M
        if venue == "bn":
            require(int(row[6]) == close-1, "Incorrect Binance close")
            v = float(row[5])
        else:
            require(row[8] == "1", "Unconfirmed OKX minute")
            v = float(row[6])  # BTC, not contracts
        o,h,l,c = ohlc(row)
        require(0 < v < math.inf and l-.01 <= float(row[7])/v <= h+.01,
                f"Invalid volume or turnover: {venue} {close}")
        yield close, (o,h,l,c,v), row


def check_aggregate(venue, data):
    with gzip.open(JOINT/"inputs"/(venue+".csv.gz"), "rt") as f:
        reader = csv.reader(f)
        require(next(reader) == ["t","open","high","low","close","volume"], "Five-minute schema")
        prior = {int(t): tuple(map(float,x)) for t,*x in reader}
    ends = sorted(t for t in data if t%STEP == 0)
    require(len(ends)*5 == len(data), "Partial five-minute groups")
    for t in ends:
        b = [data[t-j*M] for j in range(4,-1,-1)]
        o,h,l,c,v = zip(*b)
        aggregate = (o[0],max(h),min(l),c[-1],math.fsum(v))
        require(all(abs(a-b) <= 1e-8 for a,b in zip(aggregate,prior[t],strict=True)),
                f"Five-minute OHLCV mismatch: {venue} {t}")


def run(folder, verify):
    specs = list(requests())
    raw = folder/"raw"
    if not verify:
        require(not folder.exists(), "Use a new directory")
        raw.mkdir(parents=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            for (v,t), payload in pool.map(collect, specs):
                (raw/f"{v}-{t}.json.gz").write_bytes(gzip.compress(payload, mtime=0))
    outputs, sources, hashes = {}, [], {}
    data, originals = {"bn": {}, "okx": {}}, {}
    for (v,t), url in specs:
        name = f"raw/{v}-{t}.json.gz"
        blob = (folder/name).read_bytes()
        hashes[name] = sha(blob)
        payload = gzip.decompress(blob)
        rows = unpack(url, payload)
        sources.append((name,url,len(rows),sha(payload)))
        for close, values, row in window(v,t,rows):
            require(originals.setdefault((v,close),row) == row,
                    f"Conflicting overlapping responses: {v} {close}")
            data[v][close] = values
    outputs["sources.csv"] = table("file,url,rows,raw_sha256", sources)
    for v, series in data.items():
        check_aggregate(v, series)
        encoded = table("t,open,high,low,close,volume",
                        [(t,*series[t]) for t in sorted(series)])
        outputs[v+"-minutes.csv.gz"] = gzip.compress(encoded, mtime=0)
        print(v, len(series), "minutes,", len(series)//5, "frozen five-minute bars matched")
    for name, blob in outputs.items():
        target = folder/name
        if verify:
            saved = target.read_bytes()
            require((gzip.decompress(saved) == gzip.decompress(blob) if name.endswith(".gz")
                     else saved == blob), f"Archive mismatch: {name}")
            hashes[name] = sha(saved)
        else:
            target.write_bytes(blob)
            hashes[name] = sha(blob)
    manifest = "".join(f"{value}  {name}\n" for name,value in sorted(hashes.items()))
    if verify:
        require((folder/"SHA256SUMS").read_text() == manifest, "Checksum mismatch")
    else:
        (folder/"SHA256SUMS").write_text(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    run(args.directory, args.verify)
