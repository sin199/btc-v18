"""Replacement runner for the failed first attempt. Two independent file cursors."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from mmap import ACCESS_READ, mmap
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

from margin_clock.common import M, PRIMARY, check, filehash, save
from margin_clock.raw_days import download
from ...forecast import verify
from .decode import by_id, by_time
from .requests import Q, ROOT


def two_reads(f, requests):
    """Map from byte zero on both sides. No cursor is ever shared."""
    parts = []
    with mmap(f.fileno(), 0, access=ACCESS_READ) as ids, mmap(f.fileno(), 0, access=ACCESS_READ) as times:
        for t, first, count in requests:
            ids.seek(0)
            times.seek(0)
            a = by_id(ids, first, count)
            b = by_time(times, t)
            check(np.array_equal(a, b) and len(a) == count > 0, (t, "independent readers"))
            parts.append(a)
    return np.vstack(parts)


def extract(day, scheduled, target, exe, folders):
    with TemporaryDirectory(dir=target.parent) as td:
        tmp = Path(td)
        name = "BTCUSDT-trades-"+day.date+".zip"
        source = next((f for f in folders if (f/name).is_file() and (f/(name+".CHECKSUM")).is_file()), tmp)
        z = download(day.to_dict(), source)
        check(z.stat().st_size == day.bytes, "bytes")
        with ZipFile(z) as zipfile:
            check(zipfile.namelist() == [z.stem+".csv"] and
                  0 < zipfile.infolist()[0].file_size < 1_200_000_000, "member")
        origin = pd.Timestamp(day.date, tz="UTC").value//10**6
        with (tmp/"raw").open("x+b") as f:
            subprocess.run(["unzip", "-p", str(z)], check=True, stdout=f)
            f.seek(0)
            clock = pd.read_csv(BytesIO(subprocess.check_output([str(exe), str(origin)], stdin=f)))
            check(np.array_equal(clock.minute, np.arange(1440)) and
                  clock["count"].sum() == day.records, "all minutes")
            stamps = np.where(clock["count"] > 0, origin+M*clock.minute+clock.delay, 0)
            grid = np.column_stack([stamps, clock.price, clock["count"]]).astype("<i8")
            check(sha256(grid.tobytes()).hexdigest() == day.verified, "daily fingerprint")
            rows = [(r.start, int(clock.trade_id.iat[r.minute]), int(clock["count"].iat[r.minute]))
                    for r in scheduled.itertuples()]
            values = two_reads(f, rows)
        with (tmp/"rows.npz").open("xb") as stream:
            np.savez_compressed(stream, trades=values, digest=sha256(values.tobytes()).hexdigest())
        (tmp/"rows.npz").replace(target)


def run(cache, exe, dest, mirrors, jobs):
    verify("DECODER", "EXTRACT")
    cache.mkdir(exist_ok=True, parents=True)
    base = ROOT/"index_gap"
    book = pd.read_csv(base/"rank-days.csv").merge(pd.read_csv(base/"rank-lock/days.csv"),
                                                on=["date", "sha256"], validate="1:1").set_index("date", drop=False)
    with np.load(base/"rank-market/first.npz", allow_pickle=False) as x:
        grid = np.stack([x[k].astype(np.int64) for k in ("count", "delay", "price")], axis=1)
    bins = pd.read_csv(Q/"bins.csv")
    source = filehash(Q.parent.parent/"EXTRACT.sha256")

    def work(item):
        name, bins_day = item
        day = book.loc[name]
        wanted = bins_day.start.to_list()
        key = sha256((source+day.sha256+str(wanted)).encode()).hexdigest()
        file = cache/(name+"-"+key+".npz")
        if not file.exists():
            extract(day, bins_day, file, exe.resolve(strict=True), mirrors)
        with np.load(file, allow_pickle=False) as z:
            a = z["trades"]
            digest = sha256(a.tobytes()).hexdigest()
            check(digest == z["digest"].item(), "stored records")
        check(a.dtype == np.dtype("<i8") and np.all(np.diff(a[:, 0]) > 0) and
              np.all(np.diff(a[:, 1]) >= 0) and (a[:, 2] > 0).all(), "monotonic")
        check(np.unique(a[:, 1]//M*M).tolist() == wanted, "requested minutes")
        out = []
        for t in wanted:
            i, j = np.searchsorted(a[:, 1], (t, t+M))
            v = a[i:j]
            check((len(v), int(v[0, 1])-t, int(v[0, 2])) == tuple(grid[(t-PRIMARY)//M]), "opening print")
            out.append(dict(start=t, day=name, count=len(v), first_id=v[0, 0], last_id=v[-1, 0],
                            first_ms=v[0, 1], last_ms=v[-1, 1], open=v[0, 2], high=v[:, 2].max(),
                            low=v[:, 2].min(), close=v[-1, 2], hash=sha256(v.tobytes()).hexdigest()))
        meta = day[["date", "url", "sha256", "bytes", "records", "verified"]].to_dict()
        meta.update(minutes=len(out), selected=len(a), key=key, trades=digest)
        print(name, len(out), len(a), flush=True)
        return meta, out

    with ThreadPoolExecutor(jobs) as pool:
        sections = list(pool.map(work, bins.groupby("date")))
    days = pd.DataFrame([a for a, _ in sections])
    rows = pd.DataFrame([r for _, data in sections for r in data])
    check(rows.start.to_list() == bins.start.to_list(), "every minute")
    dest.mkdir()
    save(days, dest/"days.csv")
    save(rows, dest/"extract.csv")
    print("Verified days", len(days), "minutes", len(rows), "prints", days.records.sum(),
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
