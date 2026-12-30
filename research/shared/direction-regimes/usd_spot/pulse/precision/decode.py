"""Decode a bounded slice of each exchange day twice. Keep public data outside Git."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from mmap import ACCESS_READ, mmap
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

from margin_clock.common import M, PRIMARY, check, filehash, save
from margin_clock.raw_days import download
from ...forecast import verify
from .requests import ROOT, Q


def by_id(raw, initial, count):
    # First ID and record count come from the full C++ sweep, not the timestamp index.
    key = str(initial).encode()+b","
    if raw[:len(key)] == key:
        raw.seek(0)
    else:
        at = raw.find(b"\n"+key)
        check(at >= 0, ("first trade ID", initial))
        raw.seek(at+1)
    result = np.empty((count, 3), dtype="<i8")
    for index in range(count):
        fields = raw.readline().split(b",")
        price = Decimal(fields[1].decode("ascii"))*100
        check(price == int(price) and price > 0, "cents")
        result[index] = int(fields[0]), int(fields[4]), int(price)
    return result


def boundary(raw, timestamp):
    # Sparse binary search on bytes, independent of IDs, counts and first prices.
    low = raw.find(b"\n")+1 if raw[:3] == b"id," else 0
    high = len(raw)
    while low < high:
        start = max(low, raw.rfind(b"\n", low, (low+high)//2)+1)
        end = raw.find(b"\n", start, high)
        if end < 0:
            end = high
        if int(raw[start:end].split(b",", 5)[4]) < timestamp:
            low = end+1
        else:
            high = start
    return min(low, len(raw))


def by_time(raw, start):
    i, j = boundary(raw, start), boundary(raw, start+M)
    trades = []
    for record in raw[i:j].splitlines():
        n, value, _, _, t, _ = record.split(b",", 5)
        units, _, frac = value.partition(b".")
        check(not frac[2:].strip(b"0"), "price precision")
        trades.append((int(n), int(t), 100*int(units)+int((frac+b"00")[:2])))
    return np.asarray(trades, dtype="<i8").reshape((-1, 3))


def get_slice(work, rec, wanted, binary, mirrors):
    name = "BTCUSDT-trades-"+rec["date"]+".zip"
    mirror = next((folder for folder in mirrors if (folder/name).is_file() and
                   (folder/(name+".CHECKSUM")).is_file()), work)
    path = download(rec, mirror)
    check(path.stat().st_size == rec["bytes"], "archive length")
    file = work/"tape.csv"
    with ZipFile(path) as z:
        check(z.namelist() == [path.stem+".csv"], "archive member")
        info = z.infolist()[0]
        check(0 < info.file_size < 1_200_000_000, "uncompressed size")
        with z.open(info) as f, file.open("xb") as out:
            shutil.copyfileobj(f, out, length=1 << 20)
    origin = pd.Timestamp(rec["date"], tz="UTC").value//10**6
    with file.open("rb") as handle:
        table = pd.read_csv(BytesIO(subprocess.check_output([str(binary), str(origin)], stdin=handle)))
        check(table.minute.to_list() == list(range(1440)), "grid")
        dt = np.where(table["count"] > 0, origin+table.minute*M+table.delay, 0)
        minutes = np.column_stack([dt, table.price, table["count"]]).astype("<i8")
        check(sha256(minutes.tobytes()).hexdigest() == rec["verified"] and
              table["count"].sum() == rec["records"], "public day hash")
        parts = []
        with mmap(handle.fileno(), 0, access=ACCESS_READ) as raw:
            for t in wanted:
                j = (t-origin)//M
                a = by_id(raw, int(table.trade_id.iat[j]), int(table["count"].iat[j]))
                b = by_time(raw, t)
                check(np.array_equal(a, b) and len(a) > 0 and
                      a[0, 1] == dt[j] and a[0, 2] == table.price.iat[j], (t, "independent readers"))
                parts.append(a)
    return np.vstack(parts)


def run(cache, binary, target, mirrors, jobs):
    verify("BINS", "DECODER")
    cache.mkdir(parents=True, exist_ok=True)
    plan = pd.read_csv(Q/"bins.csv")
    catalog = ROOT/"index_gap"
    archive = pd.read_csv(catalog/"rank-days.csv")
    links = pd.read_csv(catalog/"rank-lock/days.csv")
    metadata = archive.merge(links, on=["date", "sha256"], validate="one_to_one").set_index("date", drop=False)
    grid = np.load(catalog/"rank-market/first.npz", allow_pickle=False)
    first, delay, count = (grid[x].astype(np.int64) for x in ("price", "delay", "count"))
    code = filehash(Q.parent.parent/"DECODER.sha256")
    binary = binary.resolve(strict=True)

    def one_day(job):
        date, group = job
        item = metadata.loc[date].to_dict()
        requested = group.start.to_list()
        key = sha256((code+item["sha256"]+str(requested)).encode()).hexdigest()
        target_file = cache/(date+"-"+key+".npz")
        if not target_file.exists():
            with TemporaryDirectory(dir=cache) as location:
                temp = Path(location)
                trades = get_slice(temp, item, requested, binary, mirrors)
                with (temp/"data.npz").open("xb") as f:
                    np.savez_compressed(f, trades=trades, sha=sha256(trades.tobytes()).hexdigest())
                (temp/"data.npz").replace(target_file)
        with np.load(target_file, allow_pickle=False) as evidence:
            arr = evidence["trades"]
            signature = sha256(arr.tobytes()).hexdigest()
            check(signature == evidence["sha"].item(), "resumed slice")
        check(arr.dtype == np.dtype("<i8") and (np.diff(arr[:, 0]) > 0).all() and
              (np.diff(arr[:, 1]) >= 0).all() and (arr[:, 2] > 0).all(), "sequence")
        check(np.unique(arr[:, 1]//M*M).tolist() == requested, "time scope")
        result = []
        for q in requested:
            ix = np.searchsorted(arr[:, 1], [q, q+M])
            a = arr[ix[0]:ix[1]]
            k = (q-PRIMARY)//M
            check(len(a) == count[k] and a[0, 1] == q+delay[k] and a[0, 2] == first[k], "frozen first grid")
            result.append(dict(start=q, day=date, count=len(a), first_id=a[0, 0], last_id=a[-1, 0],
                               first_ms=a[0, 1], last_ms=a[-1, 1], open=a[0, 2], high=a[:, 2].max(),
                               low=a[:, 2].min(), close=a[-1, 2], hash=sha256(a.tobytes()).hexdigest()))
        record = {k: item[k] for k in ["date", "url", "sha256", "bytes", "records", "verified"]}
        record.update(minutes=len(requested), selected=len(arr), key=key, trades=signature)
        print(date, len(requested), len(arr), flush=True)
        return record, result

    with ThreadPoolExecutor(jobs) as pool:
        sections = list(pool.map(one_day, plan.groupby("date")))
    days = pd.DataFrame([a for a, _ in sections])
    samples = pd.DataFrame([r for _, block in sections for r in block])
    check(samples.start.to_list() == plan.start.to_list(), "minute plan")
    target.mkdir()
    save(days, target/"days.csv")
    save(samples, target/"extract.csv")
    print("Verified days", len(days), "minutes", len(samples), "prints", days.records.sum(),
          "selected", days.selected.sum(), "bytes", days.bytes.sum())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cache", type=Path)
    p.add_argument("binary", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--mirrors", type=Path, nargs="*", default=[])
    p.add_argument("--jobs", type=int, choices=[1, 2], default=1)
    a = p.parse_args()
    run(a.cache, a.binary, a.target, a.mirrors, a.jobs)
