"""An independent, exact reader of every public statistical observation and missing interval."""
from datetime import datetime, timezone
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import csv
import json
import sys

import numpy as np


def require(ok, where):
    if not ok:
        raise ValueError(where)


def convert(text):
    if text.isdecimal():
        return int(text)*100000000, 0
    digits = text.split(".")
    if len(digits) == 2 and all(x.isdecimal() for x in digits) and len(digits[1]) <= 8:
        return int(digits[0])*100000000 + int(digits[1].ljust(8, "0")), 0
    value = Fraction(text)*100000000
    require(value >= 0, "negative")
    return round(value), int(value.denominator != 1)


def spans(mask):
    points = np.diff(np.r_[0, mask, 0].astype(np.int8))
    return np.flatnonzero(points == 1), np.flatnonzero(points == -1)


def report(cache, source, out):
    grid = np.load(source/"positions.npy", allow_pickle=False, mmap_mode="r")
    meta = json.loads((source/"summary.json").read_text())
    start = int(datetime(2021, 12, 1, tzinfo=timezone.utc).timestamp())*1000
    end = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())*1000
    with (source/"pages.csv").open() as f:
        pages = list(csv.DictReader(f))
    require(grid.shape == ((end-start)//60000, 2) and len(pages) == 548, "dimensions")
    require(sha256(grid.tobytes()).hexdigest() == meta["grid"], "digest")
    n = rounded = 0
    facts = []
    missing = []
    days = []
    for i, side in enumerate(["long", "short"]):
        cursor = start
        for page in (p for p in pages if p["side"] == side):
            finish = min(cursor+576000000, end)
            require(cursor == int(page["start"]) and finish == int(page["end"]), "coverage")
            url = ("https://api-pub.bitfinex.com/v2/stats1/pos.size:1m:tBTCUSD:" +
                   side+f"/hist?start={cursor}&end={finish-1}&limit=10000&sort=1")
            raw = (cache/f"{side}-{cursor}.json").read_bytes()
            require(page["url"] == url and len(raw) == int(page["bytes"]) and
                    sha256(raw).hexdigest() == page["sha256"], "wrong archived response")
            data = json.loads(raw, parse_float=str, parse_int=str)
            prev = cursor-60000
            local = [-1]*((finish-cursor)//60000)
            changes = 0
            for at, val in data:
                at = int(at)
                require(prev < at < finish and at % 60000 == 0, "out of order")
                z, r = convert(val)
                require(0 <= z < 10**16, "out of range position")
                local[(at-cursor)//60000] = z
                prev = at
                changes += r
            require(changes == int(page["rounded"]) and len(data) == int(page["rows"]) and
                    len(local)-len(data) == int(page["gaps"]), "metadata")
            arr = np.array(local, dtype="<i8")
            require(sha256(arr.tobytes()).hexdigest() == page["grid"] and
                    np.array_equal(arr, grid[(cursor-start)//60000:(finish-start)//60000, i]), "observations")
            rounded += changes
            n += len(data)
            cursor = finish
        require(cursor == end, "last page")
        val = grid[:, i]
        valid = val >= 0
        flat = np.r_[False, (np.diff(val) == 0) & valid[1:]]
        gaps, closes = spans(~valid)
        a, b = spans(flat)
        for x, y in zip(gaps, closes, strict=True):
            missing.append([side, start+int(x)*60000, start+int(y)*60000, y-x])
        facts.append(dict(side=side, count=int(valid.sum()), zero=int((val == 0).sum()),
                          missing=int((~valid).sum()), max_gap=int(max(closes-gaps, default=0)),
                          flat_minutes=int(flat.sum()), max_flat_steps=int(max(b-a, default=0))))
        for j in range(0, len(val), 1440):
            stamp = datetime.fromtimestamp(start//1000+j*60, timezone.utc).date().isoformat()
            take = slice(j, j+1440)
            days.append([side, stamp, (~valid[take]).sum(), (val[take] == 0).sum(),
                         flat[take].sum(), sha256(val[take].tobytes()).hexdigest()])
    require(n == meta["observations"] and rounded == meta["rounded"] and
            meta["either_missing"] == int((grid.min(axis=1) < 0).sum()), "tally")
    output = dict(pages=len(pages), observations=n, rounded=rounded, series=facts,
                  gap_intervals=len(missing), day_digests=len(days), errors=0)
    out.mkdir()
    for name, columns, rows in [
        ("gaps", "side start_ms exclusive_ms minutes", missing),
        ("days", "side date missing zero unchanged daily_sha256", days)
    ]:
        with (out/(name+".csv")).open("x", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(columns.split())
            w.writerows(rows)
    with (out/"check.json").open("x") as f:
        json.dump(output, f, sort_keys=True, indent=2)
        f.write("\n")
    print(output)


if __name__ == "__main__":
    report(*map(Path, sys.argv[1:]))
