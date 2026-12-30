"""Pin published monthly OHLCV archives. Missing rows remain distinguishable from zero flow."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse
import csv
import io
import subprocess

import numpy as np
import pandas as pd

from margin_clock.common import check, M, save

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE_URL = "https://data.binance.vision/data/futures/"
VENUES = dict(um="BTCUSDT", cm="BTCUSD")
BAD = np.iinfo(np.int64).min
ROLLS = pd.date_range("2021-12-01", periods=20, freq="3MS", tz="UTC")


@dataclass(frozen=True)
class Job:
    roll: pd.Timestamp
    market: str
    symbol: str
    month: pd.Timestamp

    @property
    def name(self):
        return f"{self.symbol}-1m-{self.month:%Y-%m}.zip"

    @property
    def url(self):
        return f"{BASE_URL}{self.market}/monthly/klines/{self.symbol}/1m/{self.name}"


def schedule():
    for roll in ROLLS:
        expiry = roll + pd.offsets.MonthEnd(4)
        expiry -= pd.Timedelta(days=(expiry.weekday()-4) % 7)
        for venue, ticker in VENUES.items():
            for offset in (-1, 0, 1, 2):
                yield Job(roll, venue, f"{ticker}_{expiry:%y%m%d}", roll+pd.DateOffset(months=offset))


def fetch(url):
    proc = subprocess.run(["curl", "--proto", "=https", "--retry", "3", "--max-time", "75",
                           "-sS", "-w", "%{http_code}", url], capture_output=True, check=True)
    code = int(proc.stdout[-3:])
    check(code in (200, 404), ("HTTP", code, url))
    return proc.stdout[:-3] if code == 200 else None


def acquire(folder, job, pinned=None):
    archive = folder/job.name
    receipt = folder/(job.name+".CHECKSUM")
    if pinned is not None:
        check(job.url == pinned["url"], job.name)
        if pinned["status"] != "OK":
            check(pinned["status"] == "HTTP404", "missing pin")
            return None
    if not receipt.is_file():
        data = fetch(job.url+".CHECKSUM")
        if data is None:
            check(pinned is None and fetch(job.url) is None, ("unverified file", job.url))
            return None
        with receipt.open("xb") as f:
            f.write(data)
    fingerprint, filename = receipt.read_text().split()
    check(filename.lstrip("*") == job.name and len(fingerprint) == 64, job.name)
    if pinned is not None:
        check(fingerprint == pinned["sha256"], ("version changed", job.name))
    if not archive.is_file():
        data = fetch(job.url)
        check(data and sha256(data).hexdigest() == fingerprint, ("download hash", job.name))
        with archive.open("xb") as f:
            f.write(data)
    check(sha256(archive.read_bytes()).hexdigest() == fingerprint, ("archive hash", job.name))
    return archive


def bounds(job):
    a, b = job.month, job.month+pd.DateOffset(months=1)
    return a.value//10**6, b.value//10**6


def parse(job, path):
    a, b = bounds(job)
    net = np.full((b-a)//M, BAD, dtype="<i8")
    facts = dict(roll=job.roll.strftime("%Y-%m"), venue=job.market, symbol=job.symbol,
                 month=job.month.strftime("%Y-%m"), url=job.url, status="HTTP404",
                 sha256="", bytes=0, expected=len(net), rows=0, missing=len(net),
                 zero=0, first_ms=0, last_ms=0, total=0, buy=0)
    if path is not None:
        with ZipFile(path) as z:
            member = job.name[:-4]+".csv"
            check(z.namelist() == [member], ("member", job.name))
            raw = z.read(member)
        skip = int(raw.startswith(b"open_time,"))
        data = pd.read_csv(io.BytesIO(raw), header=None, skiprows=skip, float_precision="round_trip")
        check(data.shape[1] == 12 and len(data) and np.isfinite(data.to_numpy()).all(), job.name)
        t = data[0].to_numpy()
        check(np.issubdtype(t.dtype, np.integer) and (np.diff(t) > 0).all()
              and a <= t[0] <= t[-1] < b and (t % M == 0).all()
              and (data[6].to_numpy() == t+M-1).all(), ("clock", job.name))
        o, h, l, c, v, n, q = data[[1, 2, 3, 4, 5, 8, 9]].to_numpy().T
        scale = 1000 if job.market == "um" else 1
        vol = np.rint(v*scale).astype(np.int64)
        buy = np.rint(q*scale).astype(np.int64)
        check(np.array_equal(vol/scale, v) and np.array_equal(buy/scale, q),
              ("quantity precision", job.name))
        check(((h >= np.maximum(o, c)) & (l <= np.minimum(o, c)) & (l > 0) & (n >= 0)
               & (n == np.floor(n)) & ((vol == 0) == (n == 0)) & (buy >= 0) & (buy <= vol)).all(),
              ("prices or volume", job.name))
        net[(t-a)//M] = 2*buy-vol
        facts.update(status="OK", sha256=sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size,
                     rows=len(data), missing=len(net)-len(data), zero=int((vol == 0).sum()),
                     first_ms=int(t[0]), last_ms=int(t[-1]), total=int(vol.sum()), buy=int(buy.sum()))
    facts["flow_sha256"] = sha256(net.tobytes()).hexdigest()
    return net, facts


def read_pins(pins):
    with pins.open() as f:
        rows = list(csv.DictReader(f))
    check([r["url"] for r in rows] == [j.url for j in schedule()], "pinned roll schedule")
    return {r["url"]: r for r in rows}


def hashes(cache, pins=HERE/"inputs/quarters.csv"):
    for job, row in zip(schedule(), read_pins(pins).values(), strict=True):
        if row["status"] != "OK":
            check(row["status"] == "HTTP404" and not row["sha256"], "pin status")
            continue
        path = cache/job.name
        check(sha256(path.read_bytes()).hexdigest() == row["sha256"], job.name)


def collect(cache, output, pins):
    cache.mkdir(exist_ok=True, parents=True)
    frozen = read_pins(pins) if pins else {}

    def worker(job):
        path = acquire(cache, job, frozen.get(job.url))
        return parse(job, path)[1]

    rows = []
    with ThreadPoolExecutor(4) as pool:
        for row in pool.map(worker, schedule()):
            rows.append(row)
            if len(rows) % 8 == 0:
                print(row["roll"], len(rows), "checked", flush=True)
    meta = pd.DataFrame(rows)
    check(len(meta) == 160 and meta.url.is_unique, "contract inventory")
    print(meta.groupby(["venue", "status"])[["bytes", "rows", "missing", "zero"]].sum())
    with TemporaryDirectory(dir=output.parent) as td:
        path = Path(td)/"quarters.csv"
        save(meta, path)
        if pins:
            check(path.read_bytes() == pins.read_bytes(), "source manifest changed")
        with output.open("xb") as f:
            f.write(path.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--discover", action="store_true", help="new study only, no historical pins")
    args = parser.parse_args()
    collect(args.cache, args.output, None if args.discover else HERE/"inputs/quarters.csv")
