"""Independent public-price reconstruction with no imports from the OF01 scorer."""
from bisect import bisect_left, bisect_right
from decimal import Decimal
from math import isclose
from pathlib import Path
import csv
import gzip
import sys

import numpy as np

from quarter_flow.prints import read as load_boundaries
from .common import HERE, ROOT, M, SPLITS, ensure, verify, write_json

TICK_START = 1701388800000
CANDLE_START = 1638316800000


def opening(ticks, ts):
    k = (ts-TICK_START)//M
    price, delay, count, anomaly = [int(column[k]) for column in ticks]
    ensure(count > 0 and price > 0 and delay < 10000 and not anomaly, "entry")
    return price, ts+delay


def at(candles, t):
    return candles[(t-CANDLE_START)//M]


def scan(prices, backup, level, start, finish, exact, order=True):
    hi = (501*level+499)//500
    lo = 499*level//500
    for k in range((finish-start)//M):
        t = start+k*M
        _, h, l = at(prices, t)[:3]
        if h < hi and l > lo:
            continue
        if not order:
            return k, t, 0
        if exact and (k == 5 or h >= hi and l <= lo):
            for _, stamp, px in backup[t]:
                if px <= lo or px >= hi:
                    return k, int(stamp), 1 if px >= hi else -1
            raise AssertionError("unobserved crossing")
        ensure(h < hi or l > lo, "unresolved order")
        return k, t, 1 if h >= hi else -1
    return -1, 0, 0


def catalog():
    groups = {k: [] for k in SPLITS}
    with gzip.open(ROOT/"premium/market/waves.csv.gz", "rt") as stream:
        for w in csv.DictReader(stream):
            key, t = w["window"], int(w["touch"])
            if key in groups and SPLITS[key][0] <= t < SPLITS[key][1]:
                groups[key].append((t, int(w["anchor"]), int(w["side"])))
    for roster in groups.values():
        ensure(all(b[0]-a[0] >= 60*M for a, b in zip(roster, roster[1:])), "wave spacing")
    return groups


def run(bars, backup, out):
    verify("ORIGIN", "BINANCE", "LOCK", "RESULT")
    p = np.load(bars/"perp.npy", allow_pickle=False, mmap_mode="r")
    with np.load(ROOT/"index_gap/rank-market/first.npz", allow_pickle=False) as z:
        t = [z[k] for k in ("price", "delay", "count", "suspect")]
    with (ROOT/"onset_clock/settlements.csv").open() as file:
        fees = {int(x["event_ms"]): Decimal(x["rate"])*Decimal(x["mark"])*100 for x in csv.DictReader(file)}
    stamp = sorted(fees)
    samples = load_boundaries(backup)
    waves = catalog()
    counters = dict(paths=0, early_prices=0, funding=0, activation_checks=0, wave_checks=0, errors=0)
    with gzip.open(HERE/"results/paths.csv.gz", "rt") as file:
        for x in csv.DictReader(file):
            lag, d = int(x["minutes"]), int(x["d"])
            r = d+lag*M
            detailed = lag <= 5
            price, u = opening(t, r)
            end, v = opening(t, r+30*M)
            i = (d-M-TICK_START)//M
            ensure(not t[3][i:i+lag+32].any(), "flagged duration")
            checks = dict(entry=price, entry_ms=u, end=end, end_ms=v, received=r,
                          actual=(end > price)-(end < price))
            for k in (1, 5, 15):
                value, _ = opening(t, r+k*M)
                checks.update({f"mark_{k}": value, f"dir_{k}": (value > price)-(value < price), f"flag_{k}": 0})
                counters["early_prices"] += 1
            # Half-open training/evaluation candles; the first threshold touch is measured from the print.
            pre = scan(p, samples, int(at(p, d-M)[3]), d, r, False, order=False)[0]
            k, moment, target = scan(p, samples, price, r, r+30*M, detailed)
            full = int(moment-(u if detailed else r) >= 5*M)
            if detailed and k == 5:
                counters["activation_checks"] += 1
            checks.update(pre=pre, first_min=k, side=target, full_five=full,
                          ready=int(pre < 0 and full), reversal=int(target*checks["actual"] == -1))
            start, stop = bisect_right(stamp, u), bisect_right(stamp, v)
            take = stamp[start:stop]
            ensure(len(take) <= 1, "funding")
            checks["event"] = take[0] if take else 0
            counters["funding"] += bool(take)
            for key, val in {"move": Decimal((end-price)*10_000)/price,
                             "expense": fees.get(checks["event"], Decimal(0))*10_000/price,
                             "turns": Decimal(end+price)/price}.items():
                ensure(isclose(float(x[key]), float(val), abs_tol=2e-10), ("funding or gross", key))
            # Search all original waves to avoid matching a signal with more than one event.
            pool = waves[x["window"]]
            j = bisect_left(pool, (r+5*M, ))
            match = pool[j] if j < len(pool) and pool[j][0] <= r+30*M else (0, 0, 0)
            w, anchor, direction = match
            if w and detailed and w-r in (5*M, 30*M):
                price0 = int(at(p, anchor)[0])
                point = next(row for row in samples[w] if abs(int(row[2])-price0)*500 >= price0)
                when = int(point[1])
                ensure((int(point[2])-price0)*direction > 0, "event side")
                counters["wave_checks"] += 1
            else:
                when = w
            clock = u if detailed else r
            valid = int(5*M <= when-clock <= 30*M)
            checks.update(wave_start=w, anchor_start=anchor, side_start=direction, valid=valid,
                          by=int(valid and clock <= anchor))
            for key, value in checks.items():
                ensure(int(x[key]) == value, ("path", key, d, lag, x[key], value))
            counters["paths"] += 1
    ensure(counters["paths"] == 3684, "coverage")
    counters["catalog"] = {k: len(v) for k, v in waves.items()}
    write_json(out, counters)
    print(counters)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
