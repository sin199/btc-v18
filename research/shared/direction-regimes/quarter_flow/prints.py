"""Re-read the selected public days with the prior two independent byte readers and C++ daily sweep."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import argparse

import numpy as np
import pandas as pd

from margin_clock.common import M, PRIMARY, check, filehash, save
from usd_spot.pulse.precision.extract import extract
from .flow import HERE, ROOT, verify
from .receipts import market


def jobs():
    path = ROOT/"index_gap"
    old = pd.read_csv(path/"rank-days.csv")
    links = pd.read_csv(path/"rank-lock/days.csv")
    dates = old.merge(links, on=["date", "sha256"], validate="1:1").set_index("date", drop=False)
    bins = pd.read_csv(HERE/"paths/bins.csv")
    check(len(dates) == 1096 and bins.start.is_unique and bins.start.is_monotonic_increasing, "market pins")
    return [(dates.loc[day], frame) for day, frame in bins.groupby("date", sort=True)]


def name(day, tasks):
    version = filehash(HERE/"PRICE.sha256")+filehash(HERE/"READER.sha256")
    tag = sha256((version+day.sha256+str(tasks.start.tolist())).encode()).hexdigest()
    return f"{day.date}-{tag}.npz"


def verified(path):
    with np.load(path, allow_pickle=False) as z:
        a = z["trades"]
        check(sha256(a.tobytes()).hexdigest() == z["digest"].item() and a.dtype == np.dtype("<i8") and
              (np.diff(a[:, 0]) > 0).all() and (np.diff(a[:, 1]) >= 0).all() and
              (a[:, 2] > 0).all(), "raw tape")
    return a


def run(cache, binary, output, mirrors, workers):
    verify("ORIGIN", "PATHS", "PRICE", "READER")
    cache.mkdir(exist_ok=True, parents=True)
    price, delay, count, _ = market()
    binary = binary.resolve(strict=True)

    def pull(item):
        day, tasks = item
        path = cache/name(day, tasks)
        if not path.exists():
            extract(day, tasks, path, binary, mirrors)
        a = verified(path)
        check(np.unique(a[:, 1]//M*M).tolist() == tasks.start.tolist(), day.date)
        row = day[["date", "url", "sha256", "bytes", "records", "verified"]].to_dict()
        row.update(slots=len(tasks), selected=len(a), digest=sha256(a.tobytes()).hexdigest())
        spans = []
        for req in tasks.itertuples():
            t = int(req.start)
            i = (t-PRIMARY)//M
            lo, hi = np.searchsorted(a[:, 1], (t, t+M))
            v = a[lo:hi]
            check((len(v), v[0, 1], v[0, 2]) == (count[i], t+delay[i], price[i]), (t, "first trade"))
            spans.append(dict(day=day.date, start=t, tasks=req.tasks, count=len(v),
                              first_id=v[0, 0], last_id=v[-1, 0], first_ms=v[0, 1], last_ms=v[-1, 1],
                              open=v[0, 2], high=v[:, 2].max(), low=v[:, 2].min(), close=v[-1, 2],
                              digest=sha256(v.tobytes()).hexdigest()))
        print(day.date, len(tasks), "verified", flush=True)
        return row, spans

    with ThreadPoolExecutor(workers) as pool:
        checks = list(pool.map(pull, jobs()))
    days = pd.DataFrame([j for j, _ in checks])
    bars = pd.DataFrame([r for _, spans in checks for r in spans])
    check(bars.tasks.str.contains("monthly").sum() ==
          pd.read_csv(HERE/"lock/calls.csv").query("clock == 'Q'").month.nunique(), "sample complete")
    output.mkdir()
    save(days, output/"days.csv")
    save(bars, output/"minutes.csv")
    print("days, archives bytes, trades, extracted", len(days), days.bytes.sum(),
          days.records.sum(), len(bars), bars["count"].sum())


def read(cache):
    book = {}
    pins = pd.read_csv(HERE/"source/days.csv").set_index("date")
    frames = pd.read_csv(HERE/"source/minutes.csv").set_index("start")
    for day, tasks in jobs():
        a = verified(cache/name(day, tasks))
        check(sha256(a.tobytes()).hexdigest() == pins.loc[day.date, "digest"], day.date)
        for start in tasks.start:
            lo, hi = np.searchsorted(a[:, 1], (start, start+M))
            v = a[lo:hi]
            check(sha256(v.tobytes()).hexdigest() == frames.loc[start, "digest"], start)
            book[start] = v
    check(len(book) == len(frames), "minute coverage")
    return book


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cache", type=Path)
    ap.add_argument("exe", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--mirror", action="append", type=Path, default=[])
    ap.add_argument("--jobs", type=int, default=2, choices=(1, 2, 3))
    args = ap.parse_args()
    run(args.cache, args.exe, args.output, args.mirror, args.jobs)
