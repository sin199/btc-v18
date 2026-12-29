"""Second path from daily decoded records. Never calls the slicer, packer or expiry routines."""
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from .schedule import HERE, check, read, verify


def date(base):
    return datetime.fromtimestamp(base/1000, timezone.utc).date().isoformat()


def restore(z, prefix, columns):
    ends = z[prefix+"_bounds"].tolist()
    flat = np.column_stack([z[prefix+"_"+n] for n in columns]).astype(np.int64).cumsum(axis=0)
    check(ends[0] == 0 and ends[-1] == len(flat), "column length")
    return [flat[a:b] for a, b in zip(ends, ends[1:])]


def histories(cache, counts):
    hashes = {r["date"]: r for r in read(HERE/"market/days.csv")}
    days = {r["date"]: r for r in read(HERE/"lock/days.csv")}
    seen = set()

    @lru_cache(maxsize=2)
    def raw(day):
        key = date(day*86400000)
        with np.load(cache/(key+".npz"), allow_pickle=False) as z:
            a = z["tape"]
            check(int(z["base"]) == day*86400000 and z["raw"].item() == days[key]["sha256"], key)
            check(sha256(a.tobytes()).hexdigest() == hashes[key]["slice_sha"], "day digest")
            check(len(a) == int(hashes[key]["rows"]) and a[:, 5].sum() == int(hashes[key]["trades"]), key)
            check(int(z["gaps"]) == int(hashes[key]["gap_transitions"]), "gap count")
            a = a.astype(np.int64)
            a[:, 0] += day*86400000
            seen.add(key)
            return a

    for r in read(HERE/"expiry.csv"):
        t = int(r["d"])
        lo, hi = (t-60000)//86400000, (t+2109999)//86400000
        counts["spanning_midnight"] += int(hi != lo)
        days_here = np.vstack([raw(day) for day in range(lo, hi+1)])
        part = days_here[(t-60000 <= days_here[:, 0]) & (days_here[:, 0] < t+2110000)]
        part[:, 0] -= t
        yield r, part
    check(seen == set(days) == set(hashes), "all days accounted for")
    counts["days"] = len(seen)


def decision(r, data, count):
    t = int(r["d"])
    previous = data[data[:, 0] < 0][-1]
    p = int(previous[4])
    check(p == int(r["anchor"]) and previous[0]+t == int(r["anchor_ms"]), "previous trade")
    a = data[(data[:, 0] >= 0) & (data[:, 0] < 285000)]
    check(len(a) > 0, "empty observation")
    start = max(120000, int(a[0, 0])+15001)
    check(int(r["available"]) == start, "availability")
    for field, side in (("expires", int(r["X"])), ("reverse_expires", -int(r["X"]))):
        change = a[:, 2]-p if side == 1 else p-a[:, 3]
        reached = change*1000 >= p
        first = np.flatnonzero(reached)
        end = max(120000, int(a[first[0], 0])+15001) if len(first) else 300001
        check(int(r[field]) == end, "prefix crossing")
        points = {120000, 300000, start-1, start, end, end-1}
        points.update((120000+(t//60000+i*7883) % 180001 for i in range(13)))
        for lag in sorted(points):
            if 120000 <= lag <= 300000:
                observed = change[a[:, 0] < lag-15000]
                clear = bool(len(observed) and observed.max()*1000 < p)
                check(clear == (start <= lag < int(r[field])), "stopped prefix")
                if field == "expires" and lag in (120000, 300000):
                    check(int(clear) == int(r["fast" if lag == 120000 else "slow"]), "receipt")
                count["prefix_probes"] += 1
        count["forward_checks"] += 1


def run(cache, dest):
    verify("PINS", "LOCK", "SOURCE", "BEFORE", "MARKET", "RULES")
    with np.load(HERE/"market/before.npz", allow_pickle=False) as a:
        prefix = restore(a, "pre", ("ms", "high", "low"))
        anchors, ds = a["anchor"], a["d"]
    with np.load(HERE/"market/after.npz", allow_pickle=False) as z:
        first, last = (restore(z, s, ("ms", "price")) for s in ("entry", "end"))
        high, low = z["high"], z["low"]
        check(np.array_equal(z["d"], ds), "same times")
    stat = Counter()
    for i, (r, rows) in enumerate(histories(cache, stat)):
        check(ds[i] == int(r["d"]), "row order")
        decision(r, rows, stat)
        earlier = rows[rows[:, 0] < 0][-1, [0, 4]]
        check(np.array_equal(earlier, anchors[i]), "prior quote")
        hist = rows[(rows[:, 0] >= 0) & (rows[:, 0] < 300000)]
        upper, lower, updates = 0, 10**15, []
        for dt, h, l in hist[:, [0, 2, 3]]:
            if h > upper or l < lower:
                upper, lower = max(h, upper), min(l, lower)
                updates.append((dt, upper, lower))
        check(np.array_equal(updates, prefix[i]), "running extremes")
        for sec, other in ((0, first[i]), (1800000, last[i])):
            times = rows[:, 0]-sec
            selected = (120000 <= times) & (times < 310000)
            check(np.array_equal(np.column_stack([times[selected], rows[selected, 1]]), other), "millisecond grid")
            stat["first_quotes"] += len(other)
        sec = rows[(rows[:, 0] >= 0) & (rows[:, 0] < 2100000)]
        seconds = sec[:, 0]//1000
        up = np.zeros(2100, dtype=np.int64)
        down = np.full(2100, 10**15, dtype=np.int64)
        np.maximum.at(up, seconds, sec[:, 2])
        np.minimum.at(down, seconds, sec[:, 3])
        check(np.array_equal(up, high[i]) and np.array_equal(np.where(up > 0, down, 0), low[i]), "second extrema")
        stat["empty_seconds"] += int(np.count_nonzero(up == 0))
        stat["seconds"] += 2100
        stat["slots"] += 1
    check(stat["slots"] == len(ds) == len(first) == len(last) == len(prefix), "all calls")
    with dest.open("x") as f:
        json.dump(stat, f, sort_keys=True, indent=2)
        f.write("\n")
    print(dict(stat))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
