"""Separate the causal message history from the retiming outcomes, with per-day input receipts."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from .archive import windows
from .schedule import HERE, M, DAY, check, read, verify, save, ranges, utc

EARLIEST = 120000
LATEST = 300000
HORIZON = 1800000
DEADLINE = 10000
EXTENT = HORIZON+LATEST+DEADLINE


def validate(path, row, clocks):
    with np.load(path, allow_pickle=False) as data:
        a = data["tape"]
        base = int(data["base"])
        check(base % DAY == 0 and utc(base) == row["date"], "timestamp")
        check(str(data["raw"]) == row["sha256"] and str(data["checked"]) == row["verified"], "day receipts")
        check(data["bounds"].tolist() == windows(clocks, base), "timestamp ranges")
        check(a.dtype == "<i4" and a.shape[1] == 6 and len(a) > 0, "cache shape")
        check((np.diff(a[:, 0]) > 0).all() and (a[:, 5] > 0).all(), "cache sequence")
        check((a[:, 2] >= np.maximum(a[:, 1], a[:, 4])).all() and
              (a[:, 3] <= np.minimum(a[:, 1], a[:, 4])).all() and (a[:, 3] > 0).all(), "extrema")
        check(sha256(a.tobytes()).hexdigest() == str(data["digest"]), "selected slice checksum")
        check(int(data["review"]) == int(row["review"]), "independent check schedule")
        rec = dict(date=row["date"], rows=len(a), trades=int(a[:, 5].sum()),
                   gap_transitions=int(data["gaps"]), slice_sha=str(data["digest"]), review=int(data["review"]))
    return a, rec


def selected(d, getter):
    pieces = []
    for date in sorted(ranges(d)):
        base = (d-M)//DAY*DAY if utc(d-M) == date else (d+EXTENT-1)//DAY*DAY
        day = getter(date)
        lo, hi = np.searchsorted(day[:, 0], [d-base-M, d-base+EXTENT])
        part = day[lo:hi].copy()
        part[:, 0] += base-d
        pieces.append(part)
    block = np.concatenate(pieces, axis=0)
    check((np.diff(block[:, 0]) > 0).all() and block[0, 0] >= -M and block[-1, 0] < EXTENT, "clock coverage")
    return block


def compress(z):
    # Store the last observed minute close and only updates to running high/low.
    t = z[:, 0]
    start = np.searchsorted(t, 0)
    end = np.searchsorted(t, LATEST)
    check(start > 0 and end > start, "missing reference minute or observation path")
    anchor = z[start-1, [0, 4]].copy()
    front = z[start:end, :4]
    h = np.maximum.accumulate(front[:, 2])
    l = np.minimum.accumulate(front[:, 3])
    new = np.r_[True, (np.diff(h) > 0) | (np.diff(l) < 0)]
    prefix = np.column_stack((front[new, 0], h[new], l[new]))
    # Milliseconds are relative to d, not actual trade times offset from the last fill.
    quotes = []
    for move in (0, HORIZON):
        a, b = np.searchsorted(t, [EARLIEST+move, LATEST+DEADLINE+move])
        section = z[a:b, :2].copy()
        section[:, 0] -= move
        quotes.append(section)
    # Trade extrema per UTC second, excluding empty seconds from either touch test.
    sec = z[start:np.searchsorted(t, LATEST+HORIZON)]
    bucket, which = np.unique(sec[:, 0]//1000, return_index=True)
    high = np.zeros((LATEST+HORIZON)//1000, dtype="<i4")
    low = high.copy()
    high[bucket] = np.maximum.reduceat(sec[:, 2], which)
    low[bucket] = np.minimum.reduceat(sec[:, 3], which)
    return anchor, prefix, quotes[0], quotes[1], high, low


def pack(entries, tag, names, target):
    sizes = np.array(list(map(len, entries)), dtype="<i8")
    target[tag+"_bounds"] = np.cumsum(np.r_[0, sizes])
    matrix = np.concatenate(entries, axis=0)
    for j, key in enumerate(names):
        # Differences improve compression. The first row is relative to zero, not to a later date.
        target[tag+"_"+key] = np.diff(matrix[:, j], prepend=np.int32(0)).astype("<i4")


def run(cache, output):
    verify("PINS", "LOCK", "SOURCE")
    clocks = [int(c["d"]) for c in read(HERE/"lock/calls.csv")]
    days = {r["date"]: r for r in read(HERE/"lock/days.csv")}
    receipts = {}
    @lru_cache(maxsize=3)
    def daily(date):
        a, meta = validate(cache/(date+".npz"), days[date], clocks)
        receipts[date] = meta
        return a
    data = defaultdict(list)
    for d in clocks:
        sample = compress(selected(d, daily))
        for key, values in zip(("anchor", "running", "entry", "end", "high", "low"), sample, strict=True):
            data[key].append(values)
    check(receipts.keys() == days.keys(), "requested dates")
    output.mkdir()
    save(output/"days.csv", [receipts[k] for k in sorted(days)])
    x = {"d": np.array(clocks, dtype="<i8"), "anchor": np.stack(data["anchor"])}
    pack(data["running"], "pre", ["ms", "high", "low"], x)
    np.savez_compressed(output/"before.npz", **x)
    y = {"d": x["d"]}
    for tag in ("entry", "end"):
        pack(data[tag], tag, ["ms", "price"], y)
    for name in ("high", "low"):
        y[name] = np.stack(data[name])
    np.savez_compressed(output/"after.npz", **y)
    info = dict(days=len(days), dates_redecoded=sum(r["review"] for r in receipts.values()),
                daily_prints=sum(int(r["records"]) for r in days.values()),
                unique_slice_prints=sum(r["trades"] for r in receipts.values()),
                unique_ms=sum(r["rows"] for r in receipts.values()),
                id_transitions=sum(r["gap_transitions"] for r in receipts.values()),
                signals=len(clocks), entry_points=int(y["entry_bounds"][-1]), end_points=int(y["end_bounds"][-1]))
    (output/"facts.json").write_text(json.dumps(info, sort_keys=True, indent=2)+"\n")
    print(info)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
