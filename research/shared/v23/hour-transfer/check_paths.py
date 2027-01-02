"""Independent LC11 quote and signed cash-flow replay.

python -B check_paths.py BARS ARC OUT NEW_REPORT_JSON
Forecast construction is checked separately. Pool membership is never collapsed
for scoring, but simultaneous prices are computed just once.
"""
from bisect import bisect_right
from decimal import Decimal
from hashlib import file_digest
import json
from math import fsum
from pathlib import Path
import sys

import numpy as np
import pandas as pd

MIN = 60_000
HOUR = 60*MIN
START = 1733011200000  # 2024-12-01 UTC
END = 1796083200000    # 2026-12-01 UTC
BAR_START = 1638316800000
PRICE_START = 1701388800000
PERP = "perp.npy"
TRADES = "index_gap/rank-market/first.npz"
RATES = "onset_clock/settlements.csv"
FINGERPRINTS = {
    PERP: "4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35",
    TRADES: "c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520",
    RATES: "dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b",
}
ARMS = "OPRQDELV"
LAGS = (2, 5)
BP = {"gross_long", "funding_long", "gross", "funding", "net14", "net30"}
TOL = 1e-8


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def read_market(bars, arc):
    files = {k: (bars if k == PERP else arc) / k for k in FINGERPRINTS}
    for k, path in files.items():
        require(digest(path) == FINGERPRINTS[k], "sha256 " + k)
    offset = (PRICE_START - BAR_START) // MIN
    tape = np.load(files[PERP], allow_pickle=False, mmap_mode="r")[offset:]
    n = (END - PRICE_START) // MIN
    require(tape.shape == (n, 7) and tape.dtype == np.int64, PERP)
    with np.load(files[TRADES], allow_pickle=False) as z:
        price, delay, count, flag = [z[k] for k in ("price", "delay", "count", "suspect")]
    require(all(a.shape == (n,) for a in (price, delay, count, flag)), TRADES)
    bad = (flag != 0) | (tape[:, 4] <= 0)
    rates = pd.read_csv(files[RATES], dtype={"rate": str, "mark": str})
    events = rates.event_ms.tolist()
    require(all(i < j for i, j in zip(events, events[1:])), RATES)
    fees = [Decimal(r.rate) * Decimal(r.mark) for r in rates.itertuples()]
    return tape, price, delay, count, bad, events, fees


def selections(path):
    lock = pd.read_csv(path, keep_default_na=False)
    require(list(lock.columns) == ["pool", "t", "hour", *ARMS], "lock columns")
    require(set(lock.pool) == set("JXHK"), "pool keys")
    require(lock[list(ARMS)].isin([-1, 1]).all().all(), "direction")
    require(lock.t.between(START, END - 36*MIN).all() and
            (lock.t % (5*MIN) == 0).all(), "outside clock")
    require((lock.hour == lock.t // HOUR * HOUR).all(), "hour")
    pools = {}
    for key, rows in lock.groupby("pool"):
        rows = rows.sort_values("t")
        require((np.diff(rows.t) >= HOUR).all(), ("overlap", key))
        if key in "HK":
            require((rows.t == rows.hour).all() and (rows.O == rows.V).all(), key)
        pools[key] = rows
    require(len(pools["J"]) == 711 and len(pools["X"]) == 716, "historical counts")
    require(set(pools["J"].t).isdisjoint(pools["X"].t), "J/X overlap")
    require(pools["H"].t.tolist() == list(range(START, END, HOUR)), "hourly coverage")
    require(pools["K"].t.isin(pools["H"].t).all(), "gate outside H")
    return pools


def replay(market, t, lag):
    tape, price, delay, count, bad, events, fees = market
    k = (t - PRICE_START) // MIN
    i, j = k+lag, k+lag+30

    def quote(u):
        x = int(price[u])
        if bad[u] or count[u] <= 0 or not 0 <= delay[u] < 10_000 or x != tape[u, 0]:
            return 0
        return x if x > 0 else 0

    x, y = quote(i), quote(j)
    dx, dy = int(delay[i]), int(delay[j])
    actual = int(y > x) - int(y < x) if x and y else 0
    p = int(tape[k-1, 3])
    lo = min(x, int(min(tape[k:i, 2])))
    hi = max(x, int(max(tape[k:i, 1])))
    fresh = x > 0 and not any(bad[k:i]) and 500*max(hi-p, p-lo) < p
    first, touch, strict = -2, 0, 0
    if x and not any(bad[i:j]):
        first = -1
        distance = (x + 499) // 500
        for u in range(i, j):
            up = int(tape[u, 1]) >= x + distance
            down = int(tape[u, 2]) <= x - distance
            if up or down:
                first, touch = u-i, int(up) - int(down)
                if fresh and touch == actual and (first > 5 or (first == 5 and int(delay[u]) >= dx)):
                    strict = actual
                break
    nevents, gross, funding = 0, None, None
    if x and y:
        start = bisect_right(events, t + lag*MIN + dx)
        stop = bisect_right(events, t + (lag+30)*MIN + dy)
        nevents = stop - start
        gross = float(Decimal(10_000*(y-x)) / x)
        funding = float(sum(fees[start:stop], Decimal(0)) * 1_000_000 / x)
    return dict(t=t, lag=lag, entry=x, exit=y, entry_ms=dx, exit_ms=dy,
                fresh=int(fresh), first=first, touch=touch, actual=actual,
                strict_side=strict, gross_long=gross, events=nevents, funding_long=funding)


def aggregate(pool, arm, lag, side, rows):
    # Signed values are derived from market prices and funding, never from the
    # candidate's quotes file. Missing prices count as misses but have no P&L.
    n = len(rows)
    hits = sum(s == q["actual"] for s, q in rows)
    strict = sum(s == q["strict_side"] for s, q in rows)
    valid = [(s, q) for s, q in rows if q["gross_long"] is not None]
    gross = funding = net14 = net30 = None
    if valid:
        gross = fsum(s*q["gross_long"] for s, q in valid)/len(valid)
        funding = fsum(s*q["funding_long"] for s, q in valid)/len(valid)
        net14, net30 = gross-funding-14, gross-funding-30
    return dict(pool=pool, arm=arm, lag=lag, side=side, n=n, hits=hits,
                accuracy=hits/n if n else None, fresh=sum(q["fresh"] for _, q in rows),
                strict=strict, missing=n-len(valid), events=sum(q["events"] for _, q in valid),
                gross=gross, funding=funding, net14=net14, net30=net30)


def summaries(pools, lookup):
    for key, pool in pools.items():
        for arm in ARMS.rstrip("V") if key in "HK" else ARMS:
            for lag in LAGS:
                rows = [(s, lookup[t, lag]) for t, s in zip(pool.t, pool[arm])]
                for side in (0, 1, -1):
                    group = rows if not side else [r for r in rows if r[0] == side]
                    yield aggregate(key, arm, lag, side, group)


def compare(expected, path, keys):
    actual = pd.read_csv(path, keep_default_na=False, float_precision="round_trip")
    require(sorted(actual.columns) == sorted(expected.columns) and
            isinstance(actual.index, pd.RangeIndex), (path.name, "CSV fields"))
    require(len(expected) == len(actual), ("rows", len(expected), len(actual)))
    exp = expected.set_index(keys, verify_integrity=True).sort_index()
    got = actual.set_index(keys, verify_integrity=True).sort_index()
    require(exp.index.equals(got.index), ("keys", list(exp.index.symmetric_difference(got.index)[:3])))
    errors = {}
    for col in exp:
        if col in BP or col == "accuracy":
            blank = got[col].eq("")
            require(blank.equals(exp[col].isna()), ("missing", col))
            v = got.loc[~blank, col].astype(float)
            diff = (v - exp.loc[~blank, col].astype(float)).abs()
            ok = diff.le(TOL if col in BP else 1e-12)
            errors[col] = float(diff.max()) if len(diff) else 0.0
        else:
            ok = got[col].eq(exp[col])
        if not ok.all():
            key = ok.index[~ok][0]
            raise ValueError((col, key, "expected", exp.at[key, col], "received", got.at[key, col]))
    return errors


def main(bars, arc, out, dest):
    lock, raw, table = (out / f"{name}.csv" for name in ("locked", "quotes", "summary"))
    market = read_market(bars, arc)
    pools = selections(lock)
    times = sorted(set().union(*(pool.t for pool in pools.values())))
    lookup = {(t, lag): replay(market, t, lag) for t in times for lag in LAGS}
    quotes = pd.DataFrame(lookup.values())
    summary = pd.DataFrame(summaries(pools, lookup))
    quote_errors = compare(quotes, raw, ["t", "lag"])
    summary_errors = compare(summary, table, ["pool", "arm", "lag", "side"])
    mismatches = market[0][:, 6] != market[3]
    start = (START - PRICE_START) // MIN
    report = dict(verified=True, sources=len(FINGERPRINTS),
                  sha256={f.name: digest(f) for f in (lock, raw, table)},
                  count_minutes=len(mismatches), count_mismatches=int(mismatches.sum()),
                  test_count_mismatches=int(mismatches[start:].sum()),
                  unique_times=len(times), selections={k: len(v) for k, v in pools.items()},
                  quote_rows=len(quotes), summary_rows=len(summary),
                  unique_missing_pairs=int(quotes.gross_long.isna().sum()),
                  unique_settlements=int(quotes.events.sum()),
                  max_abs_error_quotes=quote_errors, max_abs_error_summary=summary_errors,
                  tolerance_bp=TOL)
    with dest.open("x", encoding="utf-8") as f:
        json.dump(report, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
