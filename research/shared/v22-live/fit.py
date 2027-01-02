"""Fit exactly one V22-08 fold. The right endpoint is not a requested bar."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
from pathlib import Path
import numpy as np

import collect

CUTOFF = int(datetime(2026, 12, 19, tzinfo=timezone.utc).timestamp()) * 1000
collect.START = CUTOFF - 113 * collect.DAY
collect.TEST = collect.END = CUTOFF
import feed
import forecast

# The original fit_fold reports the test boundary in metadata, not a test label.
forecast.TIMES = np.append(forecast.TIMES, CUTOFF)


def gather(cache, archive):
    cache.mkdir(exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        for group in (collect.jobs, collect.minute_jobs):
            jobs = group(cache)
            for n, _ in enumerate(pool.map(collect.page, jobs), 1):
                if n % 25 == 0 or n == len(jobs):
                    print(group.__name__, n, len(jobs), flush=True)

    def order(path):
        kind, left, end, attempt = path.stem.split("_")
        return kind, int(left), -int(end), int(attempt)

    with archive.open("xb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as z:
        for path in sorted(cache.glob("*.json"), key=order):
            z.write(path.read_bytes())


def fit(archive):
    a, repairs, checks, statuses = feed.rebuild(archive)
    assert len(a) == 113 * 288 and forecast.TIMES[-1] == CUTOFF
    x, scale = forecast.design(a)
    meta, params = forecast.fit_fold(a, x, scale, 0)
    if params is None:
        raise RuntimeError(f"not enough data {meta}")
    assert meta["last_label"] < meta["cal_start"] < CUTOFF
    meta.update(archive=feed.sha(archive), repairs=len(repairs), status=statuses,
                audit_rows=len(checks), audit_equal=sum(r[2] == 1 for r in checks))
    return meta


if __name__ == "__main__":
    assert __debug__
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("--collect", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.collect:
        gather(args.collect, args.archive)
        print("archive", feed.sha(args.archive))
    if args.out:
        model = fit(args.archive)
        feed.emit(args.out, model)
        print({k: v for k, v in model.items() if k not in ("coef", "mu", "sd")})
        print("model", feed.sha(args.out))
