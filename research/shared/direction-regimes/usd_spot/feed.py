"""Bitstamp public 5-minute candles. Retain a private raw cache, never infer activity from a filled close."""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import numpy as np

LOW = (date(2022, 5, 30) - date(1970, 1, 1)).days * 86400
END = (date(2026, 12, 1) - date(1970, 1, 1)).days * 86400
STEP = 300
PAIRS = ("BTC", "USDT")
UNIT = 10**8
GRID = (END-LOW)//STEP
THROTTLE = threading.Lock()
LAST = 0.
ABORT = threading.Event()


def require(good, message):
    if not good:
        raise ValueError(message)


def sha(raw):
    return sha256(raw).hexdigest()


def pages():
    for first in range(LOW, END, 864*STEP):
        for asset in PAIRS:
            yield asset, first, min(first+864*STEP, END)


def url(asset, first, end):
    require(asset in PAIRS and LOW <= first < end <= END and
            first % STEP == end % STEP == 0 and (end-first)//STEP <= 1000, "bounds")
    return (f"https://www.bitstamp.net/api/v2/ohlc/{asset.lower()}usd/"
            f"?step=300&limit={(end-first)//STEP}&start={first}&end={end-1}")


def filename(asset, first, end):
    return f"{asset}-{first}-{end}.json.gz"


def parse(page, raw):
    asset, start, end = page
    data = json.loads(raw)["data"]
    require(data["pair"] == asset+"/USD", "asset")
    a = np.zeros(((end-start)//STEP, 2), dtype="<i8")
    times = set()
    last = start-STEP
    for row in data["ohlc"]:
        s = int(row["timestamp"])
        require(start <= s < end and s % STEP == 0 and s > last, ("order/grid", page, s))
        last = s
        times.add(s)
        o, h, l, c, v = (Decimal(row[k]) for k in ("open", "high", "low", "close", "volume"))
        require(0 < l <= min(o, c) <= max(o, c) <= h and v >= 0, ("invalid OHLCV", s))
        z = c * UNIT
        require(z == int(z), ("price precision", s))
        a[(s-start)//STEP] = (int(z), int(v > 0))
    require(len(times) > 0, ("empty", page))
    return a


def get(link):
    global LAST
    for attempt in range(4):
        with THROTTLE:
            if ABORT.is_set():
                raise RuntimeError("Download stopped")
            time.sleep(max(0., .32-(time.monotonic()-LAST)))
            LAST = time.monotonic()
        try:
            with urlopen(link, timeout=35) as response:
                require(response.status == 200 and response.geturl() == link, "response")
                return response.read(3_000_000)
        except HTTPError as e:
            if e.code < 500 or attempt == 3:
                ABORT.set()
                raise
        except (URLError, OSError):
            if attempt == 3:
                ABORT.set()
                raise
        time.sleep(2**(attempt+1))


def download(cache, page):
    path = cache / filename(*page)
    if path.exists():
        parse(page, gzip.decompress(path.read_bytes()))
        return False
    raw = get(url(*page))
    parse(page, raw)
    with path.open("xb") as out:
        out.write(gzip.compress(raw, compresslevel=5, mtime=0))
    return True


def collect(cache, workers=2):
    cache.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(workers) as pool:
        jobs = [pool.submit(download, cache, p) for p in pages()]
        try:
            n = 0
            for i, job in enumerate(jobs, 1):
                n += job.result()
                if i % 50 == 0 or i == len(jobs):
                    print(i, len(jobs), "pages verified,", n, "downloaded", flush=True)
        finally:
            ABORT.set()
            for job in jobs:
                job.cancel()


def build(cache, dest):
    tape = np.zeros((GRID, 2, 2), dtype="<i8")
    audit = []
    for page in pages():
        asset, begin, end = page
        raw = gzip.decompress((cache/filename(*page)).read_bytes())
        a = parse(page, raw)
        tape[(begin-LOW)//STEP:(end-LOW)//STEP, PAIRS.index(asset)] = a
        audit.append(dict(asset=asset, first=begin, stop=end, observed=int((a[:, 0] > 0).sum()),
                          active=int(a[:, 1].sum()), bytes=len(raw), raw=sha(raw),
                          canonical=sha(a.tobytes()), url=url(*page)))
    report = dict(start=LOW, stop=END, interval=STEP, rows=GRID, pages=len(audit),
                  grid=sha(tape.tobytes()), active=tape[:, :, 1].sum(axis=0).tolist(),
                  missing=(tape[:, :, 0] == 0).sum(axis=0).tolist(),
                  pairs=PAIRS, bytes=sum(x["bytes"] for x in audit))
    dest.mkdir()
    with (dest/"pages.csv").open("x") as f:
        w = csv.DictWriter(f, fieldnames=list(audit[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(audit)
    with (dest/"feed.json").open("x") as f:
        print(json.dumps(report, indent=2, sort_keys=True), file=f)
    np.save(dest/"dollar.npy", tape, allow_pickle=False)
    print(report)


if __name__ == "__main__":
    action, folder = sys.argv[1], Path(sys.argv[2])
    if action == "fetch":
        collect(folder)
    elif action == "build":
        build(folder, Path(sys.argv[3]))
    else:
        raise SystemExit("fetch CACHE or build CACHE NEW_OUTPUT")
