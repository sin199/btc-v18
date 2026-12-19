"""Decode the public archive on a fixed time grid. No data download on replay."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

from collect import BEGIN, DAY, END, M, SOURCES, START, STOP, endpoint, jobs

F = 5 * M
T0 = START - 28 * DAY
TIMES = np.arange(T0, STOP, F)
INDEX = (TIMES-BEGIN)//F-1
PATH = Path(__file__).resolve().parent


def write(path, fields, rows):
    with path.open("xb") as raw:
        dest = (gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0)
                if path.suffix == ".gz" else raw)
        with io.TextIOWrapper(dest, encoding="utf-8", newline="") as out:
            w = csv.writer(out, lineterminator="\n")
            w.writerow(fields.split())
            w.writerows(rows)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    data = {k: np.full(((END-BEGIN)//(M*m), 6), np.nan)
            for k, (_, _, m) in SOURCES.items()}
    used = {k: np.zeros(len(v), dtype=bool) for k, v in data.items()}
    urls = {endpoint(k, b, 288): (k, a, b) for k, a, b, _ in jobs(None)}
    counts = Counter()
    with gzip.open(path, "rt") as stream:
        for line in stream:
            item = json.loads(line)
            k, lo, hi = urls[item["url"]]
            step = M*SOURCES[k][-1]
            counts[f"{k}_http_{item['status']}"] += 1
            assert item["start_ns"] <= item["end_ns"]
            if item["exit"] or "body" not in item:
                continue
            body = item["body"]
            assert sha256(body.encode()).hexdigest() == item["sha256"]
            try:
                payload = json.loads(body)
            except ValueError:
                continue
            if payload.get("code") != "0":
                continue
            rows = payload["data"]
            if rows and int(rows[-1][0]) > lo:
                cut = int(rows[-1][0])
                urls[endpoint(k, cut, (cut-lo)//step)] = (k, lo, cut)
            for row in rows:
                t = int(row[0])
                assert lo <= t < hi and t % step == 0
                i = (t-BEGIN)//step
                assert not used[k][i], (k, t, "duplicate")
                used[k][i] = True
                trade = k in ("swap", "minute")
                assert len(row) == (9 if trade else 6)
                o, h, l, c = map(float, row[1:5])
                if not (row[-1] == "1" and 0 < l <= min(o, c) <= max(o, c) <= h < np.inf):
                    counts[k+"_invalid"] += 1
                    continue
                data[k][i, :4] = o, h, l, c
                if trade:
                    volume = list(map(float, row[5:8]))
                    if all(0 < x < np.inf for x in volume):
                        data[k][i, 4:] = volume[1:]
                    else:
                        counts[k+"_bad_volume"] += 1
    for k, mask in used.items():
        counts[k+"_missing"] = int((~mask).sum())
    m = data["minute"].reshape(-1, 5, 6)
    s = data["swap"]
    agg = np.column_stack((m[:, 0, 0], m[:, :, 1].max(1),
                           m[:, :, 2].min(1), m[:, -1, 3]))
    mismatch = (agg != s[:, :4]).any(1)
    counts["unreconciled_5m"] = int(mismatch.sum())
    m[mismatch] = np.nan
    s[mismatch] = np.nan
    issues = []
    for k, a in data.items():
        ok = np.isfinite(a[:, 4 if k in ("swap", "minute") else 3])
        a[~ok] = np.nan
        issues.extend((k, BEGIN + i*M*SOURCES[k][-1]) for i in np.flatnonzero(~ok))
    return data, dict(counts), issues


def state(swap):
    # Exact 0.1 USDT ticks. Truncate at T. No forward prices enter the state.
    c = swap[INDEX[:, None] + np.arange(-12, 1), 3]
    valid = np.isfinite(c).all(1)
    ticks = np.rint(np.nan_to_num(c)*10).astype(np.int64)
    assert np.array_equal(c[valid], ticks[valid]/10)
    length = np.abs(np.diff(ticks)).sum(1)
    net = np.abs(ticks[:, -1]-ticks[:, 0])
    regime = np.where(valid, ((10*net < 3*length) | (length == 0)).astype(int), -1)
    vol = np.sqrt((np.log(c[:, 1:]/c[:, :-1])**2).sum(1))*1e4
    return regime, vol


def seal(archive, history, target):
    data, counts, issues = read(archive)
    regime, vol = state(data["swap"])
    source = np.column_stack((data["swap"], data["index"][:, 3], data["mark"][:, 3]))
    bars = [[BEGIN+i*F, *(None if np.isnan(x) else x for x in row)]
            for i, row in enumerate(source[:INDEX[-1]+1])]
    raw = subprocess.check_output(
        ["node", str(PATH/"calls.cjs"), str(history.resolve())],
        input=json.dumps([int(INDEX[0]), bars], allow_nan=False).encode())
    calls = json.loads(raw)
    assert len(calls) == len(TIMES)
    target.mkdir()
    write(target/"issues.csv", "feed open_ms", issues)
    write(target/"clock.csv.gz", "T range vol_bp v15",
          ((t, int(r) if r >= 0 else None, v if r >= 0 else None, s)
           for t, r, v, s in zip(TIMES, regime, vol, calls, strict=True)))
    counts.update(archive=sha(archive), clock=sha(target/"clock.csv.gz"),
                  prefix_checks=sum(x in (-1, 1) for x in calls))
    (target/"quality.json").write_text(json.dumps(counts, sort_keys=True, indent=2)+"\n")


if __name__ == "__main__":
    assert __debug__
    seal(*map(Path, sys.argv[1:]))
